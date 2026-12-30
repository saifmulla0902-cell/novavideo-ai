from collections.abc import Callable
import inspect
import logging
from pathlib import Path
import time
from typing import Any

from gradio_client import Client
import httpx

from app.core.config import Settings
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
}

DEFAULT_NEGATIVE_PROMPT = (
    "worst quality, low quality, blurry, jittery, distorted faces, deformed limbs, static frame, watermark, subtitles"
)


class HuggingFaceWanVideoProvider(VideoProvider):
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
        self._hf_token = (settings.HF_TOKEN or "").strip()
        self._space_id = (settings.HF_VIDEO_SPACE or "").strip()
        self._timeout_seconds = max(60, int(settings.HF_VIDEO_TIMEOUT_SECONDS))
        self._http_client = http_client
        self._gradio_client_factory = gradio_client_factory

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return self._space_id or "not-configured"

    def is_configured(self) -> bool:
        return bool(self._hf_token and self._space_id)

    def capabilities(self) -> VideoCapabilities:
        # Verified against live Upsampler/wan-2-2-14b-text-to-video app.py:
        # - FIXED_FPS = 16, MAX_FRAMES_MODEL = 80 -> max 5.0s -> 4s cleanly supported (6s/8s unsupported)
        # - Resolution band: 480p only (832x480, 480x832, 640x640); 720p unsupported
        # - Negative prompt supported; ~39-40s ZeroGPU reservation at 4 steps
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=40,
        )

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
            raise ProviderExecutionError(
                "Hugging Face authentication failed. Verify HF_TOKEN has Read access."
            )
        if resp.status_code == 429:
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
            raise _classify_gradio_error(exc, self._space_id, self._hf_token) from exc

    def _validate_and_resolve_aspect_choice(self, client: Any, aspect_ratio: str) -> tuple[str, int, int]:
        expected_choice, width, height = ASPECT_RATIO_SPECS[aspect_ratio]
        try:
            api_info = client.view_api(all_endpoints=False, print_info=False, return_format="dict")
        except Exception as exc:
            raise _classify_gradio_error(exc, self._space_id, self._hf_token) from exc

        named = (api_info or {}).get("named_endpoints") or {}
        if "/generate_video" not in named:
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' changed its API and no longer exposes /generate_video."
            )

        params = named["/generate_video"].get("parameters") or []
        param_names = {
            (p.get("parameter_name") or p.get("label") or "").strip().lower()
            for p in params
            if isinstance(p, dict)
        }
        required_subset = {"prompt", "aspect_ratio", "duration_seconds"}
        if not required_subset.issubset(param_names):
            raise ProviderExecutionError(
                f"Video Space '{self._space_id}' updated its /generate_video parameters and requires API alignment."
            )

        for p in params:
            if not isinstance(p, dict):
                continue
            if (p.get("parameter_name") or "").strip().lower() == "aspect_ratio":
                ptype = p.get("type")
                choices = ptype.get("enum") if isinstance(ptype, dict) else None
                if isinstance(choices, list) and choices:
                    if expected_choice in choices:
                        return expected_choice, width, height
                    matched = next((c for c in choices if str(c).startswith(aspect_ratio)), None)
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

        if request.duration_seconds not in caps.supported_durations:
            raise ProviderExecutionError(
                f"Connected model supports durations {caps.supported_durations} seconds only."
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
        aspect_choice, width, height = self._validate_and_resolve_aspect_choice(
            client, request.aspect_ratio
        )

        prompt_text = request.normalized_prompt.strip()[: caps.max_prompt_length]
        neg_prompt = (
            request.negative_prompt.strip()[:1000]
            if request.negative_prompt and request.negative_prompt.strip()
            else DEFAULT_NEGATIVE_PROMPT
        )

        try:
            gradio_job = client.submit(
                prompt=prompt_text,
                aspect_ratio=aspect_choice,
                steps=4,
                negative_prompt=neg_prompt,
                duration_seconds=float(request.duration_seconds),
                guidance_scale=1,
                guidance_scale_2=1,
                seed=42,
                randomize_seed=True,
                api_name="/generate_video",
            )
        except Exception as exc:
            raise _classify_gradio_error(exc, self._space_id, self._hf_token) from exc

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
            raise _classify_gradio_error(exc, self._space_id, self._hf_token) from exc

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
        )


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


def _classify_gradio_error(exc: Exception, space_id: str, hf_token: str) -> Exception:
    raw = str(exc or "Unknown Space error")
    if hf_token:
        raw = raw.replace(hf_token, "[REDACTED]")
    lower = raw.lower()
    if any(phrase in lower for phrase in QUOTA_PHRASES):
        return ProviderQuotaError("Today's free GPU quota is finished. Please try again later.")
    safe_msg = raw.strip().splitlines()[0][:220] if raw.strip() else "Space execution failed"
    return ProviderExecutionError(f"Video Space '{space_id}' error: {safe_msg}")
