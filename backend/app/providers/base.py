from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass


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
class ImageGenerationInput:
    original_prompt: str
    normalized_prompt: str
    quality: str = "standard"
    aspect_ratio: str = "1:1"
    seed: int | None = None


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


@dataclass(frozen=True)
class VideoGenerationInput:
    original_prompt: str
    normalized_prompt: str
    negative_prompt: str | None = None
    duration_seconds: int = 4
    resolution: str = "480p"
    aspect_ratio: str = "16:9"
    source_image_path: str | None = None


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
