from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_IMAGE_BYTES = 10_485_760  # 10 MB upload limit
FLUX2_KLEIN_MAX_INPUT_EDGE = 504  # Strictly smaller than Cloudflare's 512x512 cap
SUPPORTED_UPLOAD_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}
SUPPORTED_UPLOAD_IMAGE_MIME_TYPES = ("image/png", "image/jpeg", "image/webp")


class ProviderError(Exception):
    """Base error for AI generation providers."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when required provider credentials are missing."""


class ProviderQuotaError(ProviderError):
    """Raised when the free daily GPU/Neuron quota is exhausted."""


class ProviderExecutionError(ProviderError):
    """Raised when an AI provider call fails or returns an invalid payload."""


@dataclass(frozen=True)
class ImageCapabilities:
    provider_name: str
    model_id: str
    supported_aspect_ratios: tuple[str, ...]
    supported_qualities: tuple[str, ...]
    supports_negative_prompt: bool
    max_prompt_length: int


@dataclass(frozen=True)
class ImageEditCapabilities:
    provider_name: str
    model_id: str
    vision_safety_model: str
    supported_aspect_ratios: tuple[str, ...]
    supported_input_mime_types: tuple[str, ...]
    max_input_bytes: int
    max_input_dimension: int
    max_prompt_length: int


@dataclass(frozen=True)
class ImageGenerationInput:
    original_prompt: str
    normalized_prompt: str
    quality: str = "standard"
    aspect_ratio: str = "1:1"
    seed: int | None = None


@dataclass(frozen=True)
class ImageEditInput:
    original_prompt: str
    normalized_prompt: str
    input_image_bytes: bytes
    input_mime_type: str = "image/png"
    aspect_ratio: str = "1:1"
    width: int = 1024
    height: int = 1024
    seed: int | None = None


@dataclass(frozen=True)
class VisionSafetyResult:
    is_safe: bool
    contains_real_person: bool
    is_minor: bool
    summary: str
    reason: str | None = None


@dataclass(frozen=True)
class ImageGenerationOutput:
    image_bytes: bytes
    mime_type: str
    file_extension: str
    width: int
    height: int
    aspect_ratio: str
    provider_name: str
    model_name: str


@dataclass(frozen=True)
class VideoCapabilities:
    provider_name: str
    model_id: str
    supported_durations: tuple[int, ...]
    supported_resolutions: tuple[str, ...]
    supported_aspect_ratios: tuple[str, ...]
    supports_image_to_video: bool
    supports_negative_prompt: bool = True
    max_prompt_length: int = 1500
    estimated_gpu_seconds: int = 40
    default_steps: int = 4
    max_steps: int = 8
    default_guidance_scale: float = 1.0
    default_guidance_scale_2: float = 2.0
    supports_audio: bool = False
    supports_steps: bool = True
    supports_guidance: bool = True
    aspect_ratios_by_resolution: dict[str, tuple[str, ...]] | None = None


@dataclass(frozen=True)
class VideoGenerationInput:
    original_prompt: str
    normalized_prompt: str
    negative_prompt: str | None = None
    duration_seconds: int = 4
    resolution: str = "480p"
    aspect_ratio: str = "16:9"
    source_image_path: str | None = None
    steps: int = 4
    guidance_scale: float = 1.0
    guidance_scale_2: float = 2.0
    include_audio: bool = False


@dataclass(frozen=True)
class VideoGenerationOutput:
    video_bytes: bytes
    mime_type: str
    file_extension: str
    width: int | None
    height: int | None
    duration_seconds: float
    aspect_ratio: str
    provider_name: str
    model_name: str
    gpu_seconds_used: int | None = None


class ImageProvider(ABC):
    """Interface for image generation providers (Cloudflare Workers AI, etc.)."""

    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @property
    @abstractmethod
    def model_id(self) -> str: ...

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def capabilities(self) -> ImageCapabilities: ...

    @abstractmethod
    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput: ...

    def is_vision_safety_configured(self) -> bool:
        return False

    def edit_capabilities(self) -> ImageEditCapabilities:
        return ImageEditCapabilities(
            provider_name=self.provider_name,
            model_id="not-configured",
            vision_safety_model="not-configured",
            supported_aspect_ratios=("1:1",),
            supported_input_mime_types=SUPPORTED_UPLOAD_IMAGE_MIME_TYPES,
            max_input_bytes=MAX_UPLOAD_IMAGE_BYTES,
            max_input_dimension=FLUX2_KLEIN_MAX_INPUT_EDGE,
            max_prompt_length=1500,
        )

    def inspect_image_safety(
        self,
        image_bytes: bytes,
        *,
        mime_type: str = "image/png",
    ) -> VisionSafetyResult:
        raise ProviderNotConfiguredError("Uploaded image safety check is unavailable.")

    def edit_image(self, request: ImageEditInput) -> ImageGenerationOutput:
        raise ProviderNotConfiguredError("Image editing provider is not configured yet.")


def _prepare_uploaded_image(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_UPLOAD_IMAGE_BYTES,
    max_edge: int | None = None,
) -> tuple[bytes, str, int, int]:
    """Validate uploaded PNG/JPEG/WebP image, strip EXIF, and optionally downscale."""
    if not raw_bytes:
        raise ProviderExecutionError("Uploaded image file is empty.")
    if len(raw_bytes) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ProviderExecutionError(f"Uploaded image exceeds the {max_mb} MB limit.")

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            if fmt not in SUPPORTED_UPLOAD_IMAGE_FORMATS:
                raise ProviderExecutionError(
                    "Unsupported uploaded image type. Only PNG, JPEG, and WebP images are allowed."
                )
            img.verify()

        with Image.open(BytesIO(raw_bytes)) as verified_img:
            verified_img.load()
            w, h = verified_img.size
            if w <= 0 or h <= 0 or (w * h) > 40_000_000:
                raise ProviderExecutionError("Uploaded image dimensions are invalid or too large.")

            normalized = ImageOps.exif_transpose(verified_img)
            if normalized.mode not in ("RGB", "RGBA"):
                normalized = normalized.convert("RGBA" if "A" in normalized.getbands() else "RGB")

            if max_edge is not None and (normalized.width > max_edge or normalized.height > max_edge):
                normalized.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

            out_buf = BytesIO()
            normalized.save(out_buf, format="PNG", optimize=True)
            return out_buf.getvalue(), "image/png", int(normalized.width), int(normalized.height)
    except ProviderExecutionError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise ProviderExecutionError(
            "Uploaded file is not a valid PNG, JPEG, or WebP image."
        ) from exc


def prepare_uploaded_image_for_edit(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_UPLOAD_IMAGE_BYTES,
    max_edge: int = FLUX2_KLEIN_MAX_INPUT_EDGE,
) -> tuple[bytes, str, int, int]:
    """
    Strictly validate uploaded image type, byte size, pixel integrity, strip EXIF metadata,
    and normalize resolution below Cloudflare FLUX.2 klein's 512x512 input constraint.
    """
    return _prepare_uploaded_image(raw_bytes, max_bytes=max_bytes, max_edge=max_edge)


def prepare_uploaded_image_for_video(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_UPLOAD_IMAGE_BYTES,
    max_edge: int = 1280,
) -> tuple[bytes, str, int, int]:
    """
    Strictly validate uploaded reference image for Image-to-Video, strip EXIF metadata,
    and normalize very large camera images cleanly while preserving aspect ratio.
    """
    return _prepare_uploaded_image(raw_bytes, max_bytes=max_bytes, max_edge=max_edge)


class VideoProvider(ABC):
    """Interface for video generation providers (implemented in Phase 6)."""

    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @property
    @abstractmethod
    def model_id(self) -> str: ...

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def capabilities(self) -> VideoCapabilities: ...

    @abstractmethod
    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput: ...

    def supports_clip_chaining(self) -> bool:
        """Whether this provider natively allows 3s/4s sub-clips for 6s/8s ffmpeg chaining."""
        return False

    def i2v_capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id="not-configured",
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=60,
        )

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        raise ProviderNotConfiguredError("Image-to-Video provider is not configured yet.")


def inspect_image_bytes(data: bytes) -> tuple[str, str, int, int]:
    """
    Sniff PNG, JPEG, or WebP magic headers and parse pixel dimensions without external C deps.
    Returns (mime_type, file_extension, width, height).
    """
    if len(data) < 16:
        raise ProviderExecutionError("Provider returned empty or corrupted image bytes.")

    # PNG: 8-byte signature + IHDR chunk (width at 16..20, height at 20..24)
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        return "image/png", "png", max(width, 1), max(height, 1)

    # JPEG: SOI 0xFF 0xD8 0xFF
    if data[:3] == b"\xff\xd8\xff":
        width, height = _parse_jpeg_dimensions(data)
        return "image/jpeg", "jpg", width, height

    # WebP: RIFF....WEBP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        width, height = _parse_webp_dimensions(data)
        return "image/webp", "webp", width, height

    raise ProviderExecutionError("Provider returned an unsupported image format.")


def _parse_jpeg_dimensions(data: bytes) -> tuple[int, int]:
    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3,
        0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB,
        0xCD, 0xCE, 0xCF,
    }
    idx = 2
    n = len(data)
    while idx + 4 < n:
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            break
        seg_len = int.from_bytes(data[idx : idx + 2], "big")
        if marker in sof_markers and idx + 7 <= n:
            height = int.from_bytes(data[idx + 3 : idx + 5], "big")
            width = int.from_bytes(data[idx + 5 : idx + 7], "big")
            return max(width, 1), max(height, 1)
        if seg_len < 2:
            break
        idx += seg_len
    return 1024, 1024


def _parse_webp_dimensions(data: bytes) -> tuple[int, int]:
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return max(width, 1), max(height, 1)
    if chunk == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        return max(width, 1), max(height, 1)
    if chunk == b"VP8 " and len(data) >= 30:
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
        if width > 0 and height > 0:
            return width, height
    return 1024, 1024
