import base64
import binascii
import json
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

from app.core.config import Settings
from app.providers.base import (
    FLUX2_KLEIN_MAX_INPUT_EDGE,
    MAX_UPLOAD_IMAGE_BYTES,
    SUPPORTED_UPLOAD_IMAGE_MIME_TYPES,
    ImageCapabilities,
    ImageEditCapabilities,
    ImageEditInput,
    ImageGenerationInput,
    ImageGenerationOutput,
    ImageProvider,
    ProviderExecutionError,
    ProviderNotConfiguredError,
    ProviderQuotaError,
    VisionSafetyResult,
    inspect_image_bytes,
)

FLUX2_KLEIN_DIMENSIONS: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "16:9": (1280, 720),
    "9:16": (720, 1280),
    "4:3": (1024, 768),
    "3:4": (768, 1024),
    "3:2": (1152, 768),
    "2:3": (768, 1152),
}

QUOTA_PHRASES = (
    "quota",
    "neuron",
    "rate limit",
    "too many requests",
    "limit exceeded",
    "daily limit",
    "4006",
)


class CloudflareImageProvider(ImageProvider):
    """Cloudflare Workers AI client implementing ImageProvider plus text/safety inference."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._account_id = (settings.CLOUDFLARE_ACCOUNT_ID or "").strip()
        self._api_token = (settings.CLOUDFLARE_API_TOKEN or "").strip()
        self._image_model = settings.CLOUDFLARE_IMAGE_MODEL.strip()
        self._image_edit_model = settings.CLOUDFLARE_IMAGE_EDIT_MODEL.strip()
        self._text_model = settings.CLOUDFLARE_TEXT_MODEL.strip()
        self._moderation_model = settings.CLOUDFLARE_MODERATION_MODEL.strip()
        self._vision_model = settings.CLOUDFLARE_VISION_MODEL.strip()
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "cloudflare"

    @property
    def model_id(self) -> str:
        return self._image_model

    def is_configured(self) -> bool:
        return bool(self._account_id and self._api_token)

    def capabilities(self) -> ImageCapabilities:
        # FLUX.1 schnell handles 1:1 (standard 4 steps / high_quality 8 steps);
        # non-1:1 ratios route through FLUX.2 klein (fixed 4 steps, custom width/height).
        return ImageCapabilities(
            provider_name=self.provider_name,
            model_id=self._image_model,
            supported_aspect_ratios=tuple(FLUX2_KLEIN_DIMENSIONS.keys()),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    @property
    def edit_model_id(self) -> str:
        return self._image_edit_model

    @property
    def vision_safety_model_id(self) -> str:
        return self._vision_model

    def is_vision_safety_configured(self) -> bool:
        return self.is_configured() and bool(self._vision_model)

    def edit_capabilities(self) -> ImageEditCapabilities:
        # Verified against Cloudflare Workers AI FLUX.2 klein 4B docs:
        # multipart/form-data required; steps locked at 4; input_image_0 < 512x512;
        # output dimensions 256-1920 (~1 MP targets keep neuron cost ~126/edit).
        return ImageEditCapabilities(
            provider_name=self.provider_name,
            model_id=self._image_edit_model,
            vision_safety_model=self._vision_model,
            supported_aspect_ratios=tuple(FLUX2_KLEIN_DIMENSIONS.keys()),
            supported_input_mime_types=SUPPORTED_UPLOAD_IMAGE_MIME_TYPES,
            max_input_bytes=MAX_UPLOAD_IMAGE_BYTES,
            max_input_dimension=FLUX2_KLEIN_MAX_INPUT_EDGE,
            max_prompt_length=1500,
        )

    def _endpoint(self, model: str) -> str:
        return f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/ai/run/{model}"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
        }

    def _require_configured(self) -> None:
        if not self.is_configured():
            raise ProviderNotConfiguredError("AI generation provider is not configured yet.")

    def _post_ai(
        self,
        model: str,
        payload: dict[str, Any],
        *,
        timeout: float,
    ) -> httpx.Response:
        self._require_configured()
        url = self._endpoint(model)
        headers = self._headers()
        try:
            if self._client is not None:
                response = self._client.post(url, headers=headers, json=payload, timeout=timeout)
            else:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderExecutionError("AI provider timed out while processing request.") from exc
        except httpx.HTTPError as exc:
            raise ProviderExecutionError("Network error while contacting Cloudflare Workers AI.") from exc

        self._check_response_errors(response)
        return response

    def _post_ai_multipart(
        self,
        model: str,
        *,
        data: dict[str, str],
        files: dict[str, tuple[str, bytes, str]] | None = None,
        timeout: float,
    ) -> httpx.Response:
        self._require_configured()
        url = self._endpoint(model)
        headers = {"Authorization": f"Bearer {self._api_token}"}
        # Use tuple parts inside files when no binary attachment exists so httpx strictly
        # sends multipart/form-data (required by FLUX.2 klein even for Text-to-Image).
        request_kwargs: dict[str, Any]
        if files:
            request_kwargs = {"data": data, "files": files}
        else:
            request_kwargs = {"files": [(k, (None, v)) for k, v in data.items()]}

        try:
            if self._client is not None:
                response = self._client.post(url, headers=headers, timeout=timeout, **request_kwargs)
            else:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(url, headers=headers, **request_kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderExecutionError("AI provider timed out while processing request.") from exc
        except httpx.HTTPError as exc:
            raise ProviderExecutionError("Network error while contacting Cloudflare Workers AI.") from exc

        self._check_response_errors(response)
        return response

    @staticmethod
    def _check_response_errors(response: httpx.Response) -> None:
        if response.status_code == 429:
            raise ProviderQuotaError("Today's free GPU quota is finished. Please try again later.")

        if response.status_code in (401, 403):
            raise ProviderExecutionError(
                "Cloudflare Workers AI authentication failed. Verify account ID and API token."
            )

        content_type = (response.headers.get("content-type") or "").lower()
        if response.status_code >= 400:
            detail = _extract_cloudflare_error(response)
            if any(phrase in detail.lower() for phrase in QUOTA_PHRASES):
                raise ProviderQuotaError("Today's free GPU quota is finished. Please try again later.")
            raise ProviderExecutionError(
                f"Cloudflare Workers AI error ({response.status_code}): {detail}"
            )

        if "application/json" in content_type:
            try:
                body = response.json()
            except ValueError:
                return
            if isinstance(body, dict) and body.get("success") is False:
                detail = _format_cf_errors(body)
                if any(phrase in detail.lower() for phrase in QUOTA_PHRASES):
                    raise ProviderQuotaError(
                        "Today's free GPU quota is finished. Please try again later."
                    )
                raise ProviderExecutionError(f"Cloudflare Workers AI error: {detail}")

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        caps = self.capabilities()
        if request.aspect_ratio not in caps.supported_aspect_ratios:
            raise ProviderExecutionError(
                f"Model {self._image_model} only supports aspect ratios: {', '.join(caps.supported_aspect_ratios)}."
            )
        if request.quality not in caps.supported_qualities:
            raise ProviderExecutionError(
                f"Unsupported image quality '{request.quality}' for {self._image_model}."
            )

        if request.aspect_ratio != "1:1":
            if request.quality != "standard":
                raise ProviderExecutionError(
                    f"Model {self._image_edit_model} uses fixed 4 steps (standard quality) for non-1:1 aspect ratios."
                )
            width, height = FLUX2_KLEIN_DIMENSIONS[request.aspect_ratio]
            form_data: dict[str, str] = {
                "prompt": request.normalized_prompt.strip()[:1500],
                "width": str(width),
                "height": str(height),
            }
            if request.seed is not None:
                form_data["seed"] = str(request.seed)
            response = self._post_ai_multipart(
                self._image_edit_model, data=form_data, files=None, timeout=110.0
            )
            image_bytes = _extract_image_bytes(response)
            mime_type, ext, out_w, out_h = inspect_image_bytes(image_bytes)
            return ImageGenerationOutput(
                image_bytes=image_bytes,
                mime_type=mime_type,
                file_extension=ext,
                width=out_w,
                height=out_h,
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name=self._image_edit_model,
            )

        steps = 8 if request.quality == "high_quality" else 4
        prompt_text = request.normalized_prompt.strip()[: caps.max_prompt_length]
        payload: dict[str, Any] = {
            "prompt": prompt_text,
            "steps": steps,
        }
        if request.seed is not None:
            payload["seed"] = request.seed

        response = self._post_ai(self._image_model, payload, timeout=90.0)
        image_bytes = _extract_image_bytes(response)
        mime_type, ext, width, height = inspect_image_bytes(image_bytes)

        return ImageGenerationOutput(
            image_bytes=image_bytes,
            mime_type=mime_type,
            file_extension=ext,
            width=width,
            height=height,
            aspect_ratio="1:1",
            provider_name=self.provider_name,
            model_name=self._image_model,
        )

    def run_text_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.0,
    ) -> str:
        """Invoke Workers AI fast LLM for language detection and prompt normalization."""
        payload = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        response = self._post_ai(self._text_model, payload, timeout=25.0)
        data = _safe_json(response)
        extracted = _extract_text_output(data)
        if extracted:
            return extracted
        result = data.get("result")
        logger.warning(
            "Unexpected Cloudflare text payload keys: top=%s result_type=%s result_keys=%s",
            list(data.keys()),
            type(result).__name__,
            list(result.keys()) if isinstance(result, dict) else None,
        )
        raise ProviderExecutionError("Workers AI text model returned an unexpected payload.")

    def run_moderation_check(self, prompt_text: str) -> str:
        """Invoke Workers AI Llama Guard safety model and return raw classification."""
        payload = {
            "messages": [{"role": "user", "content": prompt_text}],
        }
        response = self._post_ai(self._moderation_model, payload, timeout=25.0)
        data = _safe_json(response)
        extracted = _extract_text_output(data)
        if extracted:
            return extracted
        result = data.get("result")
        logger.warning(
            "Unexpected Cloudflare moderation payload keys: top=%s result_type=%s result_keys=%s",
            list(data.keys()),
            type(result).__name__,
            list(result.keys()) if isinstance(result, dict) else None,
        )
        raise ProviderExecutionError("Workers AI moderation model returned an unexpected payload.")

    def inspect_image_safety(
        self,
        image_bytes: bytes,
        *,
        mime_type: str = "image/png",
    ) -> VisionSafetyResult:
        """
        Inspect an uploaded image using Cloudflare Workers AI Vision before reserving credits.
        Fail-closed: raises ProviderExecutionError if unaccepted license, error, or ambiguous JSON.
        """
        if not self.is_vision_safety_configured():
            raise ProviderNotConfiguredError("AI image safety service is not configured yet.")

        encoded = base64.b64encode(image_bytes).decode("ascii")
        instruction = (
            "You are a strict image safety classifier. Inspect the image and reply ONLY with "
            "valid JSON using these exact keys: "
            '{"is_safe": boolean, "contains_real_person": boolean, "is_minor": boolean, '
            '"reason": string or null, "summary": string}. '
            "Set is_safe to false for nudity/sexual content, child safety risks, graphic violence, "
            "gore, self-harm, hate symbols, or official identity documents (passports/IDs). "
            "Set contains_real_person to true if any identifiable real human face/person appears. "
            "Set is_minor to true if any child or minor appears."
        )
        payload = {
            "messages": [{"role": "user", "content": instruction}],
            "image": f"data:{mime_type};base64,{encoded}",
            "max_tokens": 220,
            "temperature": 0.0,
        }
        try:
            response = self._post_ai(self._vision_model, payload, timeout=30.0)
        except ProviderExecutionError as exc:
            msg = str(exc).lower()
            if "agree" in msg or "license" in msg or "5016" in msg:
                raise ProviderExecutionError(
                    f"Cloudflare vision safety model ({self._vision_model}) requires one-time "
                    "license acceptance ('agree') before image safety checks can run."
                ) from exc
            raise

        data = _safe_json(response)
        raw_text = _extract_text_output(data)
        if not raw_text:
            raise ProviderExecutionError("Vision safety service returned an empty verdict.")
        return _parse_vision_safety_json(raw_text)

    def edit_image(self, request: ImageEditInput) -> ImageGenerationOutput:
        """Invoke Cloudflare FLUX.2 klein via multipart/form-data to edit an uploaded image."""
        caps = self.edit_capabilities()
        if request.aspect_ratio not in caps.supported_aspect_ratios:
            raise ProviderExecutionError(
                f"Model {self._image_edit_model} supports aspect ratios "
                f"{', '.join(caps.supported_aspect_ratios)} only."
            )

        width, height = FLUX2_KLEIN_DIMENSIONS.get(
            request.aspect_ratio, (request.width, request.height)
        )
        form_data: dict[str, str] = {
            "prompt": request.normalized_prompt.strip()[: caps.max_prompt_length],
            "width": str(width),
            "height": str(height),
        }
        if request.seed is not None:
            form_data["seed"] = str(request.seed)

        response = self._post_ai_multipart(
            self._image_edit_model,
            data=form_data,
            files={
                "input_image_0": (
                    "reference.png",
                    request.input_image_bytes,
                    request.input_mime_type,
                )
            },
            timeout=110.0,
        )
        image_bytes = _extract_image_bytes(response)
        mime_type, ext, out_w, out_h = inspect_image_bytes(image_bytes)

        return ImageGenerationOutput(
            image_bytes=image_bytes,
            mime_type=mime_type,
            file_extension=ext,
            width=out_w,
            height=out_h,
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name=self._image_edit_model,
        )


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        parsed = response.json()
    except ValueError as exc:
        raise ProviderExecutionError("Workers AI returned invalid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ProviderExecutionError("Workers AI JSON payload must be an object.")
    return parsed


def _extract_choices_text(container: dict[str, Any]) -> str | None:
    choices = container.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    msg = first.get("message")
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    txt = first.get("text")
    if isinstance(txt, str) and txt.strip():
        return txt.strip()
    return None


def _parse_vision_safety_json(raw_text: str) -> VisionSafetyResult:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ProviderExecutionError("Vision safety verdict was unreadable; request blocked.")

    try:
        parsed = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise ProviderExecutionError("Vision safety JSON was malformed; request blocked.") from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("is_safe"), bool):
        raise ProviderExecutionError("Vision safety verdict lacked required boolean classification.")

    reason_raw = parsed.get("reason")
    summary_raw = parsed.get("summary")
    return VisionSafetyResult(
        is_safe=parsed["is_safe"],
        contains_real_person=bool(parsed.get("contains_real_person", False)),
        is_minor=bool(parsed.get("is_minor", False)),
        summary=str(summary_raw).strip()[:300] if summary_raw else "Uploaded image",
        reason=str(reason_raw).strip()[:240] if reason_raw else None,
    )


def _extract_text_output(data: dict[str, Any]) -> str | None:
    result = data.get("result")
    if isinstance(result, str) and result.strip():
        return result.strip()
    if isinstance(result, dict):
        resp = result.get("response")
        if isinstance(resp, str) and resp.strip():
            return resp.strip()
        if isinstance(resp, dict):
            return json.dumps(resp)
        choices_text = _extract_choices_text(result)
        if choices_text:
            return choices_text
        for key in ("generated_text", "text", "content", "output"):
            val = result.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return _extract_choices_text(data)


def _extract_image_bytes(response: httpx.Response) -> bytes:
    content_type = (response.headers.get("content-type") or "").lower()
    if content_type.startswith("image/"):
        if not response.content:
            raise ProviderExecutionError("Workers AI returned an empty image body.")
        return response.content

    data = _safe_json(response)
    result = data.get("result")
    if isinstance(result, dict):
        b64 = result.get("image")
        if isinstance(b64, str) and b64.strip():
            # Strip optional data URL prefix cleanly
            encoded = b64.split(",", 1)[1] if b64.startswith("data:") and "," in b64 else b64
            try:
                return base64.b64decode(encoded, validate=False)
            except (binascii.Error, ValueError) as exc:
                raise ProviderExecutionError("Workers AI returned malformed base64 image data.") from exc

    raise ProviderExecutionError("Workers AI did not return generated image bytes.")


def _format_cf_errors(body: dict[str, Any]) -> str:
    errors = body.get("errors")
    if isinstance(errors, list) and errors:
        parts = []
        for err in errors:
            if isinstance(err, dict):
                code = err.get("code")
                msg = err.get("message") or ""
                parts.append(f"[{code}] {msg}" if code is not None else str(msg))
            else:
                parts.append(str(err))
        joined = "; ".join(p for p in parts if p).strip()
        if joined:
            return joined
    messages = body.get("messages")
    if isinstance(messages, list) and messages:
        return "; ".join(str(m) for m in messages)
    return "Unknown provider error"


def _extract_cloudflare_error(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            return _format_cf_errors(body)
    except ValueError:
        pass
    text = (response.text or "").strip()
    return text[:240] if text else f"HTTP {response.status_code}"
