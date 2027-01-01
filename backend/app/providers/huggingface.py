from collections.abc import Callable
import copy
import inspect
import logging
import math
from pathlib import Path
import time
from typing import Any

from gradio_client import Client, handle_file
import httpx
from PIL import Image

from app.core.config import Settings
from app.core.crypto import redact_hf_tokens
from app.providers.base import (
    ProviderExecutionError,
    ProviderNotConfiguredError,
    ProviderQuotaError,
    VideoCapabilities,
    VideoGenerationInput,
    VideoGenerationOutput,
    VideoProvider,
)

logger = logging.getLogger(__name__)

QUOTA_PHRASES = (
    "zerogpu",
    "gpu quota",
    "exceeded your gpu quota",
    "no gpu available",
    "quota exceeded",
    "too many requests",
    "rate limit",
    "429",
)

AUTH_ERROR_PHRASES = (
    "401 unauthorized",
    "403 forbidden",
    "invalid credentials",
    "invalid token",
    "expired token",
    "bad credentials",
    "authentication failed",
    "access token is invalid",
    "unauthorized",
)

UNAVAILABLE_SPACE_STAGES = {
    "RUNTIME_ERROR",
    "BUILD_ERROR",
    "CONFIG_ERROR",
    "STOPPED",
    "PAUSED",
    "SLEEPING",
    "NO_APP_FILE",
}

ASPECT_RATIO_SPECS: dict[str, tuple[str, int, int]] = {
    "16:9": ("16:9 (832x480)", 832, 480),
    "9:16": ("9:16 (480x832)", 480, 832),
    "1:1": ("1:1 (640x640)", 640, 640),
    "4:3": ("4:3 (768x576)", 768, 576),
    "3:4": ("3:4 (576x768)", 576, 768),
}

LTX_SUPPORTED_ASPECT_RATIOS: tuple[str, ...] = (
    "16:9",
    "9:16",
    "1:1",
    "4:3",
    "3:4",
    "3:2",
    "2:3",
)

_LTX_RATIO_VALUES: dict[str, float] = {
    "16:9": 16 / 9,
    "9:16": 9 / 16,
    "1:1": 1.0,
    "4:3": 4 / 3,
    "3:4": 3 / 4,
    "3:2": 3 / 2,
    "2:3": 2 / 3,
}

# Lightricks/LTX-2-3 DistilledPipeline (Stage 1 half-res + x2 spatial upscaler) requires /64 alignment.
# "1024p_upscaled" stays within tested <= 1536x1024 (1.57 MP, 75s ZeroGPU) budget -> 1:1, 3:2, 2:3 only.
LTX_RESOLUTION_DIMENSIONS: dict[str, dict[str, tuple[int, int]]] = {
    "512p": {
        "16:9": (896, 512),
        "9:16": (512, 896),
        "1:1": (512, 512),
        "4:3": (768, 576),
        "3:4": (576, 768),
        "3:2": (768, 512),
        "2:3": (512, 768),
    },
    "720p": {
        "16:9": (1280, 704),
        "9:16": (704, 1280),
        "1:1": (768, 768),
        "4:3": (1024, 768),
        "3:4": (768, 1024),
        "3:2": (1152, 768),
        "2:3": (768, 1152),
    },
    "1024p_upscaled": {
        "1:1": (1024, 1024),
        "3:2": (1536, 1024),
        "2:3": (1024, 1536),
    },
}

LTX_DEFAULT_FRAME_RATE = 24.0

LTX_ESTIMATED_GPU_SECONDS: dict[str, int] = {
    "512p": 39,
    "720p": 63,
    "1024p_upscaled": 98,
}


def estimate_ltx_gpu_seconds(
    duration_seconds: int,
    resolution: str,
    aspect_ratio: str | None = None,
) -> int:
    """Match Upsampler/ltx-video dynamic ZeroGPU reservation formula (24 fps, 20-110s)."""
    res_key = "512p" if resolution in ("480p", "512p") else resolution
    ratio_map = LTX_RESOLUTION_DIMENSIONS.get(res_key) or LTX_RESOLUTION_DIMENSIONS["720p"]
    default_ratio = "3:2" if res_key == "1024p_upscaled" else "16:9"
    ratio = aspect_ratio if (aspect_ratio and aspect_ratio in ratio_map) else default_ratio
    width, height = ratio_map[ratio]
    raw_frames = int(float(duration_seconds) * LTX_DEFAULT_FRAME_RATE) + 1
    aligned_frames = ((raw_frames - 1 + 7) // 8) * 8 + 1
    mpx_frames = (int(width) * int(height) * aligned_frames) / 1_000_000
    return int(min(110, max(20, 15 + 0.55 * mpx_frames)))


def predict_ltx_aspect_ratio_from_dims(width: int, height: int) -> str:
    """Snap arbitrary uploaded image dimensions to the closest supported LTX ratio."""
    if width <= 0 or height <= 0:
        return "1:1"
    target = width / height
    return min(
        LTX_SUPPORTED_ASPECT_RATIOS,
        key=lambda ratio: abs(math.log(target / _LTX_RATIO_VALUES[ratio])),
    )


def predict_ltx_aspect_ratio(image_path: str) -> str:
    with Image.open(image_path) as img:
        w, h = img.size
    return predict_ltx_aspect_ratio_from_dims(w, h)

DEFAULT_NEGATIVE_PROMPT = (
    "worst quality, low quality, blurry, jittery, distorted faces, deformed limbs, "
    "static frame, still image, frozen scene, no motion, watermark, subtitles"
)


def _clamp_param_value(
    params: list[dict[str, Any]],
    param_name: str,
    requested: float,
    *,
    fallback_min: float,
    fallback_max: float,
) -> float:
    low, high = fallback_min, fallback_max
    for p in params:
        pname = (p.get("parameter_name") or p.get("label") or "").strip().lower()
        if pname == param_name.lower():
            props = p.get("type") if isinstance(p.get("type"), dict) else {}
            comp = p.get("component_props") if isinstance(p.get("component_props"), dict) else {}
            min_v = props.get("minimum") if "minimum" in props else comp.get("minimum")
            max_v = props.get("maximum") if "maximum" in props else comp.get("maximum")
            if isinstance(min_v, (int, float)):
                low = max(fallback_min, float(min_v))
            if isinstance(max_v, (int, float)):
                high = min(fallback_max, float(max_v))
            break
    if high < low:
        return low
    return max(low, min(high, float(requested)))


class _HuggingFaceZeroGPUBase(VideoProvider):
    """Shared Hugging Face ZeroGPU Gradio runtime, validation, polling, and cleanup logic."""

    def __init__(
        self,
        *,
        hf_token: str,
        space_id: str,
        timeout_seconds: int,
        http_client: httpx.Client | None = None,
        gradio_client_factory: Callable[[str, str], Any] | None = None,
        is_personal_token: bool = False,
    ) -> None:
        self._hf_token = (hf_token or "").strip()
        self._space_id = (space_id or "").strip()
        self._timeout_seconds = max(60, int(timeout_seconds))
        self._http_client = http_client
        self._gradio_client_factory = gradio_client_factory
        self._is_personal_token = bool(is_personal_token)

    def has_space_configured(self) -> bool:
        return bool(self._space_id)

    def with_hf_token(
        self,
        hf_token: str,
        *,
        is_personal: bool = True,
    ) -> "_HuggingFaceZeroGPUBase":
        """Return a shallow clone bound to a caller-supplied HF token without mutating the shared singleton."""
        clone = copy.copy(self)
        clone._hf_token = (hf_token or "").strip()
        clone._is_personal_token = bool(is_personal)
        return clone

    def _classify_error(self, exc: Exception) -> Exception:
        return _classify_gradio_error(
            exc,
            self._space_id,
            self._hf_token,
            is_personal_token=self._is_personal_token,
        )

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return self._space_id or "not-configured"

    def is_configured(self) -> bool:
        return bool(self._hf_token and self._space_id)

    def _require_configured(self) -> None:
        if not self.is_configured():
            raise ProviderNotConfiguredError("AI generation provider is not configured yet.")

    def _check_space_runtime(self) -> None:
        url = f"https://huggingface.co/api/spaces/{self._space_id}"
        headers = {"Authorization": f"Bearer {self._hf_token}"}
        try:
            if self._http_client is not None:
                resp = self._http_client.get(url, headers=headers, timeout=12.0)
            else:
                with httpx.Client(timeout=12.0, follow_redirects=True) as client:
                    resp = client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderExecutionError(
                f"Could not reach Hugging Face video Space '{self._space_id}'. Please try again later."
            ) from exc

        if resp.status_code == 404:
            raise ProviderExecutionError(
                f"Configured video Space '{self._space_id}' was not found on Hugging Face."
            )
        if resp.status_code in (401, 403):
            if self._is_personal_token:
                raise ProviderExecutionError(
                    "Your personal Hugging Face token is invalid or lacks Read access. "
                    "Update or delete it in Settings. Reserved credits were refunded."
                )
            raise ProviderExecutionError(
                "Hugging Face authentication failed. Verify HF_TOKEN has Read access."
            )
        if resp.status_code == 429:
            if self._is_personal_token:
                raise ProviderQuotaError(
                    "Your personal Hugging Face ZeroGPU quota is exhausted for today. "
                    "Try again later or remove your token in Settings. Reserved credits were refunded."
                )
            raise ProviderQuotaError("Today's free GPU quota is finished. Please try again later.")
        if resp.status_code >= 400:
            raise ProviderExecutionError(
                f"Hugging Face Space check returned HTTP {resp.status_code} for '{self._space_id}'."
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderExecutionError("Hugging Face Space status endpoint returned invalid JSON.") from exc

        runtime = data.get("runtime") if isinstance(data, dict) else None
        stage = runtime.get("stage") if isinstance(runtime, dict) else None
        if stage in UNAVAILABLE_SPACE_STAGES:
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' is currently unavailable (status: {stage})."
            )

    def _create_gradio_client(self) -> Any:
        if self._gradio_client_factory is not None:
            return self._gradio_client_factory(self._space_id, self._hf_token)

        sig = inspect.signature(Client.__init__).parameters
        kwargs: dict[str, Any] = {}
        if "token" in sig:
            kwargs["token"] = self._hf_token
        elif "hf_token" in sig:
            kwargs["hf_token"] = self._hf_token
        try:
            return Client(self._space_id, verbose=False, **kwargs)
        except Exception as exc:
            raise self._classify_error(exc) from exc

    def _fetch_generate_video_params(self, client: Any) -> list[dict[str, Any]]:
        try:
            api_info = client.view_api(all_endpoints=False, print_info=False, return_format="dict")
        except Exception as exc:
            raise self._classify_error(exc) from exc

        named = (api_info or {}).get("named_endpoints") or {}
        if "/generate_video" not in named:
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' changed its API and no longer exposes /generate_video."
            )
        raw_params = named["/generate_video"].get("parameters") or []
        return [p for p in raw_params if isinstance(p, dict)]

    def _validate_and_resolve_aspect_choice(
        self,
        params: list[dict[str, Any]],
        aspect_ratio: str,
    ) -> tuple[str, int, int]:
        raise NotImplementedError

    def _await_gradio_video(
        self,
        gradio_job: Any,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> bytes:
        deadline = time.monotonic() + self._timeout_seconds
        processing_reported = False
        while not gradio_job.done():
            if time.monotonic() >= deadline:
                try:
                    gradio_job.cancel()
                except Exception:
                    pass
                raise ProviderExecutionError(
                    "Video generation timed out on the ZeroGPU queue. Reserved credits were refunded."
                )

            try:
                st = gradio_job.status()
                code_name = getattr(getattr(st, "code", None), "name", "")
                if not processing_reported and code_name in ("PROCESSING", "STARTING"):
                    processing_reported = True
                    if on_status is not None:
                        on_status("generating")
            except Exception:
                pass
            time.sleep(1.0)

        try:
            raw_result = gradio_job.result(timeout=15)
        except Exception as exc:
            raise self._classify_error(exc) from exc

        video_path = _extract_video_path(raw_result)
        try:
            video_bytes = Path(video_path).read_bytes()
        finally:
            try:
                Path(video_path).unlink(missing_ok=True)
            except OSError:
                pass

        if len(video_bytes) < 1024 or (b"ftyp" not in video_bytes[:64]):
            raise ProviderExecutionError("Video Space returned empty or invalid MP4 video bytes.")
        return video_bytes


class HuggingFaceWanVideoProvider(_HuggingFaceZeroGPUBase):
    """
    Hugging Face ZeroGPU Wan-family Text-to-Video provider powered by gradio_client.
    Space ID is read dynamically from Settings.HF_VIDEO_SPACE (.env) so it can be swapped
    without code changes. Never prints or leaks HF_TOKEN.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
        gradio_client_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        super().__init__(
            hf_token=settings.HF_TOKEN or "",
            space_id=settings.HF_VIDEO_SPACE or "",
            timeout_seconds=int(settings.HF_VIDEO_TIMEOUT_SECONDS),
            http_client=http_client,
            gradio_client_factory=gradio_client_factory,
        )

    def supports_clip_chaining(self) -> bool:
        return True

    def capabilities(self) -> VideoCapabilities:
        # Verified against live Upsampler/wan-2-2-14b-text-to-video app.py:
        # - FIXED_FPS = 16, MAX_FRAMES_MODEL = 80 -> max 5.0s -> 3s & 4s natively supported (6s/8s via chaining)
        # - Resolution band: 480p only (832x480, 480x832, 640x640, 768x576, 576x768)
        # - guidance_scale=1.0, guidance_scale_2=1.0 avoids the 2.2x CFG reservation penalty (~31s @ 3s, ~39s @ 4s)
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(3, 4),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=40,
            default_steps=4,
            max_steps=8,
            default_guidance_scale=1.0,
            default_guidance_scale_2=1.0,
        )

    def _validate_and_resolve_aspect_choice(
        self,
        params: list[dict[str, Any]],
        aspect_ratio: str,
    ) -> tuple[str, int, int]:
        expected_choice, width, height = ASPECT_RATIO_SPECS[aspect_ratio]
        param_names = {
            (p.get("parameter_name") or p.get("label") or "").strip().lower()
            for p in params
        }
        required_subset = {"prompt", "aspect_ratio", "duration_seconds"}
        if not required_subset.issubset(param_names):
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' updated its /generate_video parameters and requires API alignment."
            )

        for p in params:
            if (p.get("parameter_name") or "").strip().lower() == "aspect_ratio":
                ptype = p.get("type")
                choices = ptype.get("enum") if isinstance(ptype, dict) else None
                if isinstance(choices, list) and choices:
                    if expected_choice in choices:
                        return expected_choice, width, height
                    matched = next(
                        (
                            c
                            for c in choices
                            if str(c).startswith(aspect_ratio)
                            or aspect_ratio in str(c)
                            or f"{width}x{height}" in str(c)
                        ),
                        None,
                    )
                    if matched is not None:
                        return str(matched), width, height
                    raise ProviderExecutionError(
                        f"Video Space '{self._space_id}' does not support aspect ratio {aspect_ratio}."
                    )
        return expected_choice, width, height

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        self._require_configured()
        caps = self.capabilities()

        if request.duration_seconds not in (3, 4):
            raise ProviderExecutionError(
                f"Connected model supports single-clip durations {caps.supported_durations} seconds (or 3s sub-clips for 6s chaining)."
            )
        if request.resolution not in caps.supported_resolutions:
            raise ProviderExecutionError(
                f"Connected model supports resolutions {caps.supported_resolutions} only."
            )
        if request.aspect_ratio not in caps.supported_aspect_ratios:
            raise ProviderExecutionError(
                f"Connected model supports aspect ratios {caps.supported_aspect_ratios} only."
            )

        self._check_space_runtime()
        client = self._create_gradio_client()
        params = self._fetch_generate_video_params(client)
        aspect_choice, width, height = self._validate_and_resolve_aspect_choice(
            params, request.aspect_ratio
        )

        resolved_steps = int(
            round(
                _clamp_param_value(
                    params, "steps", float(request.steps), fallback_min=4, fallback_max=8
                )
            )
        )
        resolved_g1 = round(
            _clamp_param_value(
                params,
                "guidance_scale",
                float(request.guidance_scale),
                fallback_min=1.0,
                fallback_max=5.0,
            ),
            2,
        )
        resolved_g2 = round(
            _clamp_param_value(
                params,
                "guidance_scale_2",
                float(request.guidance_scale_2),
                fallback_min=1.0,
                fallback_max=5.0,
            ),
            2,
        )

        prompt_text = request.normalized_prompt.strip()[: caps.max_prompt_length]
        neg_prompt = (
            request.negative_prompt.strip()[:1000]
            if request.negative_prompt and request.negative_prompt.strip()
            else DEFAULT_NEGATIVE_PROMPT
        )

        infer_start = time.monotonic()
        try:
            gradio_job = client.submit(
                prompt=prompt_text,
                aspect_ratio=aspect_choice,
                steps=resolved_steps,
                negative_prompt=neg_prompt,
                duration_seconds=float(request.duration_seconds),
                guidance_scale=resolved_g1,
                guidance_scale_2=resolved_g2,
                seed=42,
                randomize_seed=True,
                api_name="/generate_video",
            )
        except Exception as exc:
            raise self._classify_error(exc) from exc

        video_bytes = self._await_gradio_video(gradio_job, on_status=on_status)
        actual_gpu_seconds = max(1, int(round(time.monotonic() - infer_start)))

        return VideoGenerationOutput(
            video_bytes=video_bytes,
            mime_type="video/mp4",
            file_extension="mp4",
            width=width,
            height=height,
            duration_seconds=float(request.duration_seconds),
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name=self._space_id,
            gpu_seconds_used=actual_gpu_seconds,
        )


def _predict_wan_i2v_geometry(image_path: str) -> tuple[str, int, int]:
    """Match Wan 2.2 ZeroGPU I2V aspect snapping (640x640, 832x480, or 480x832)."""
    with Image.open(image_path) as img:
        w, h = img.size
    if max(w, h) <= 0:
        return "1:1", 640, 640
    if abs(w - h) / max(w, h) <= 0.15:
        return "1:1", 640, 640
    if w > h:
        return "16:9", 832, 480
    return "9:16", 480, 832


class HuggingFaceWanI2VProvider(_HuggingFaceZeroGPUBase):
    """
    Hugging Face ZeroGPU Wan 2.2 Image-to-Video provider powered by gradio_client.
    Space ID is configured dynamically via Settings.HF_I2V_SPACE (.env).
    """

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
        gradio_client_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        super().__init__(
            hf_token=settings.HF_TOKEN or "",
            space_id=settings.HF_I2V_SPACE or "",
            timeout_seconds=int(settings.HF_VIDEO_TIMEOUT_SECONDS),
            http_client=http_client,
            gradio_client_factory=gradio_client_factory,
        )

    def supports_clip_chaining(self) -> bool:
        return True

    def i2v_capabilities(self) -> VideoCapabilities:
        # Verified against live zerogpu-aoti/wan2-2-fp8da-aoti-faster & Upsampler I2V:
        # - FIXED_FPS = 16, MAX_FRAMES_MODEL = 80 (5.0s max) -> 3s & 4s @ 480p natively supported
        # - Resolution band: 480p (auto aspect 832x480, 480x832, or 640x640 from input image)
        # - guidance_scale=1.0, guidance_scale_2=1.0 avoids the 2.2x CFG pass penalty on Upsampler I2V
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(3, 4),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=True,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=60,
            default_steps=4,
            max_steps=8,
            default_guidance_scale=1.0,
            default_guidance_scale_2=1.0,
        )

    def capabilities(self) -> VideoCapabilities:
        return self.i2v_capabilities()

    def _inspect_i2v_endpoint(self, client: Any) -> tuple[set[str], list[dict[str, Any]]]:
        params = self._fetch_generate_video_params(client)
        param_names = {
            (p.get("parameter_name") or p.get("label") or "").strip().lower()
            for p in params
        }
        required_subset = {"input_image", "prompt", "duration_seconds"}
        if not required_subset.issubset(param_names):
            raise ProviderExecutionError(
                f"Image-to-Video Space '{self._space_id}' updated its /generate_video parameters and requires API alignment."
            )
        return param_names, params

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        raise ProviderExecutionError("Use generate_image_to_video for Image-to-Video requests.")

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        self._require_configured()
        caps = self.i2v_capabilities()

        if request.duration_seconds not in (3, 4):
            raise ProviderExecutionError(
                f"Connected model supports single-clip durations {caps.supported_durations} seconds (or 3s sub-clips for 6s chaining)."
            )
        if request.resolution not in caps.supported_resolutions:
            raise ProviderExecutionError(
                f"Connected model supports resolutions {caps.supported_resolutions} only."
            )
        if not request.source_image_path or not Path(request.source_image_path).is_file():
            raise ProviderExecutionError("Prepared source image file is missing for Image-to-Video.")

        aspect_ratio, width, height = _predict_wan_i2v_geometry(request.source_image_path)
        self._check_space_runtime()
        client = self._create_gradio_client()
        param_names, params = self._inspect_i2v_endpoint(client)

        resolved_steps = int(
            round(
                _clamp_param_value(
                    params, "steps", float(request.steps), fallback_min=4, fallback_max=8
                )
            )
        )
        resolved_g1 = round(
            _clamp_param_value(
                params,
                "guidance_scale",
                float(request.guidance_scale),
                fallback_min=1.0,
                fallback_max=5.0,
            ),
            2,
        )
        resolved_g2 = round(
            _clamp_param_value(
                params,
                "guidance_scale_2",
                float(request.guidance_scale_2),
                fallback_min=1.0,
                fallback_max=5.0,
            ),
            2,
        )

        prompt_text = request.normalized_prompt.strip()[: caps.max_prompt_length]
        neg_prompt = (
            request.negative_prompt.strip()[:1000]
            if request.negative_prompt and request.negative_prompt.strip()
            else DEFAULT_NEGATIVE_PROMPT
        )

        submit_kwargs: dict[str, Any] = {
            "input_image": handle_file(request.source_image_path),
            "prompt": prompt_text,
            "steps": resolved_steps,
            "negative_prompt": neg_prompt,
            "duration_seconds": float(request.duration_seconds),
            "guidance_scale": resolved_g1,
            "guidance_scale_2": resolved_g2,
            "seed": 42,
            "randomize_seed": True,
            "api_name": "/generate_video",
        }
        if "end_image" in param_names:
            submit_kwargs["end_image"] = None

        infer_start = time.monotonic()
        try:
            gradio_job = client.submit(**submit_kwargs)
        except Exception as exc:
            raise self._classify_error(exc) from exc

        video_bytes = self._await_gradio_video(gradio_job, on_status=on_status)
        actual_gpu_seconds = max(1, int(round(time.monotonic() - infer_start)))

        return VideoGenerationOutput(
            video_bytes=video_bytes,
            mime_type="video/mp4",
            file_extension="mp4",
            width=width,
            height=height,
            duration_seconds=float(request.duration_seconds),
            aspect_ratio=aspect_ratio,
            provider_name=self.provider_name,
            model_name=self._space_id,
            gpu_seconds_used=actual_gpu_seconds,
        )


class HuggingFaceLTXVideoProvider(_HuggingFaceZeroGPUBase):
    """
    Hugging Face ZeroGPU LTX-2.3 provider (e.g. Upsampler/ltx-video or Lightricks/LTX-2-3)
    for Text-to-Video and Image-to-Video with native synchronized audio (24 fps,
    2s / 3s / 4s clips, 512p / 720p / 1024p (Upscaled)).
    Space ID is read from Settings.HF_LTX_VIDEO_SPACE (.env).
    """

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
        gradio_client_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        super().__init__(
            hf_token=settings.HF_TOKEN or "",
            space_id=settings.HF_LTX_VIDEO_SPACE or "",
            timeout_seconds=int(settings.HF_VIDEO_TIMEOUT_SECONDS),
            http_client=http_client,
            gradio_client_factory=gradio_client_factory,
        )

    def supports_clip_chaining(self) -> bool:
        return False

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(2, 3, 4),
            supported_resolutions=("512p", "720p", "1024p_upscaled"),
            supported_aspect_ratios=LTX_SUPPORTED_ASPECT_RATIOS,
            supports_image_to_video=True,
            supports_negative_prompt=False,
            max_prompt_length=1500,
            estimated_gpu_seconds=estimate_ltx_gpu_seconds(4, "720p", "16:9"),
            default_steps=4,
            max_steps=4,
            default_guidance_scale=1.0,
            default_guidance_scale_2=1.0,
            supports_audio=True,
            supports_steps=False,
            supports_guidance=False,
            aspect_ratios_by_resolution={
                res: tuple(ratios.keys())
                for res, ratios in LTX_RESOLUTION_DIMENSIONS.items()
            },
        )

    def i2v_capabilities(self) -> VideoCapabilities:
        return self.capabilities()

    def _inspect_ltx_endpoint(
        self, client: Any, *, is_i2v: bool
    ) -> tuple[set[str], list[dict[str, Any]]]:
        params = self._fetch_generate_video_params(client)
        param_names = {
            (p.get("parameter_name") or p.get("label") or "").strip().lower()
            for p in params
        }
        required = {"prompt", "duration", "height", "width"}
        if is_i2v:
            required.add("input_image")
        if not required.issubset(param_names):
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' updated its /generate_video parameters and requires API alignment."
            )
        return param_names, params

    def _run_ltx_generation(
        self,
        request: VideoGenerationInput,
        *,
        is_i2v: bool,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        self._require_configured()
        caps = self.capabilities()

        if request.duration_seconds not in caps.supported_durations:
            raise ProviderExecutionError(
                f"Connected LTX model ({self._space_id}) supports durations {caps.supported_durations} seconds only."
            )

        res_key = "512p" if request.resolution == "480p" else request.resolution
        if res_key not in LTX_RESOLUTION_DIMENSIONS:
            raise ProviderExecutionError(
                f"Connected LTX model supports resolutions {caps.supported_resolutions} only."
            )

        aspect_ratio = (request.aspect_ratio or "").strip()
        if is_i2v:
            if not request.source_image_path or not Path(request.source_image_path).is_file():
                raise ProviderExecutionError(
                    "Prepared source image file is missing for LTX Image-to-Video."
                )
            if not aspect_ratio or aspect_ratio == "auto":
                aspect_ratio = predict_ltx_aspect_ratio(request.source_image_path)

        ratio_map = LTX_RESOLUTION_DIMENSIONS[res_key]
        if aspect_ratio not in ratio_map:
            if res_key == "1024p_upscaled":
                raise ProviderExecutionError(
                    "1024p (Upscaled) on LTX-2.3 is only available for 1:1, 3:2, and 2:3 aspect ratios."
                )
            raise ProviderExecutionError(
                f"Connected LTX model does not support aspect ratio '{aspect_ratio}'."
            )

        width, height = ratio_map[aspect_ratio]
        if width % 64 != 0 or height % 64 != 0:
            raise ProviderExecutionError(
                f"LTX-2.3 target dimensions ({width}x{height}) must be divisible by 64."
            )

        self._check_space_runtime()
        client = self._create_gradio_client()
        param_names, params = self._inspect_ltx_endpoint(client, is_i2v=is_i2v)

        duration_val = round(
            _clamp_param_value(
                params, "duration", float(request.duration_seconds), fallback_min=1.0, fallback_max=10.0
            ),
            1,
        )
        prompt_text = request.normalized_prompt.strip()[: caps.max_prompt_length]

        submit_kwargs: dict[str, Any] = {
            "prompt": prompt_text,
            "duration": duration_val,
            "height": height,
            "width": width,
            "api_name": "/generate_video",
        }
        if "input_image" in param_names:
            submit_kwargs["input_image"] = (
                handle_file(request.source_image_path)
                if is_i2v and request.source_image_path
                else None
            )
        if "enhance_prompt" in param_names:
            submit_kwargs["enhance_prompt"] = False
        if "seed" in param_names:
            submit_kwargs["seed"] = 42
        if "randomize_seed" in param_names:
            submit_kwargs["randomize_seed"] = True

        infer_start = time.monotonic()
        try:
            gradio_job = client.submit(**submit_kwargs)
        except Exception as exc:
            raise self._classify_error(exc) from exc

        video_bytes = self._await_gradio_video(gradio_job, on_status=on_status)
        actual_gpu_seconds = max(1, int(round(time.monotonic() - infer_start)))

        return VideoGenerationOutput(
            video_bytes=video_bytes,
            mime_type="video/mp4",
            file_extension="mp4",
            width=width,
            height=height,
            duration_seconds=float(request.duration_seconds),
            aspect_ratio=aspect_ratio,
            provider_name=self.provider_name,
            model_name=self._space_id,
            gpu_seconds_used=actual_gpu_seconds,
        )

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        return self._run_ltx_generation(request, is_i2v=False, on_status=on_status)

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        return self._run_ltx_generation(request, is_i2v=True, on_status=on_status)


def _extract_video_path(raw_result: Any) -> str:
    video_item = raw_result[0] if isinstance(raw_result, (tuple, list)) and raw_result else raw_result
    candidate: str | None = None
    if isinstance(video_item, str):
        candidate = video_item
    elif isinstance(video_item, dict):
        if isinstance(video_item.get("video"), str):
            candidate = video_item["video"]
        elif isinstance(video_item.get("video"), dict) and isinstance(video_item["video"].get("path"), str):
            candidate = video_item["video"]["path"]
        elif isinstance(video_item.get("path"), str):
            candidate = video_item["path"]

    if not candidate or not Path(candidate).is_file():
        raise ProviderExecutionError("Video Space completed without returning an MP4 output file.")
    return candidate


def _classify_gradio_error(
    exc: Exception,
    space_id: str,
    hf_token: str,
    *,
    is_personal_token: bool = False,
) -> Exception:
    raw = redact_hf_tokens(str(exc or "Unknown Space error"), extra_token=hf_token)
    lower = raw.lower()
    if any(phrase in lower for phrase in AUTH_ERROR_PHRASES):
        if is_personal_token:
            return ProviderExecutionError(
                "Your personal Hugging Face token is invalid or lacks Read access. "
                "Update or delete it in Settings. Reserved credits were refunded."
            )
        return ProviderExecutionError(
            "Hugging Face authentication failed. Verify HF_TOKEN has Read access."
        )
    if any(phrase in lower for phrase in QUOTA_PHRASES):
        if is_personal_token:
            return ProviderQuotaError(
                "Your personal Hugging Face ZeroGPU quota is exhausted for today. "
                "Try again later or remove your token in Settings. Reserved credits were refunded."
            )
        return ProviderQuotaError("Today's free GPU quota is finished. Please try again later.")
    safe_msg = raw.strip().splitlines()[0][:220] if raw.strip() else "Space execution failed"
    return ProviderExecutionError(f"Video Space '{space_id}' error: {safe_msg}")
