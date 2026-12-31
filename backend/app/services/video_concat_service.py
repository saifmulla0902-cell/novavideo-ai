from io import BytesIO
import logging
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from PIL import Image, UnidentifiedImageError

from app.providers.base import ProviderExecutionError

logger = logging.getLogger(__name__)


def resolve_ffmpeg_executable() -> str | None:
    """
    Prefer system ffmpeg (preinstalled globally on Render's Debian 12 Native Python runtime),
    falling back cleanly to imageio-ffmpeg's bundled binary if present.
    """
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return str(exe)
    except Exception as exc:
        logger.debug("imageio-ffmpeg lookup failed: %s", exc)
    return None


def is_ffmpeg_available() -> bool:
    return resolve_ffmpeg_executable() is not None


def _parse_mp4_duration_seconds(mp4_bytes: bytes) -> float | None:
    """Read MP4 duration from top-level moov -> mvhd box without requiring ffprobe."""
    idx = 0
    total = len(mp4_bytes)
    while idx + 8 <= total:
        size = struct.unpack(">I", mp4_bytes[idx : idx + 4])[0]
        box_type = mp4_bytes[idx + 4 : idx + 8]
        header_len = 8
        if size == 1 and idx + 16 <= total:
            size = struct.unpack(">Q", mp4_bytes[idx + 8 : idx + 16])[0]
            header_len = 16
        elif size == 0:
            size = total - idx
        if size < header_len or idx + size > total:
            break
        if box_type == b"moov":
            return _scan_moov_mvhd(mp4_bytes[idx + header_len : idx + size])
        idx += size
    return None


def _scan_moov_mvhd(moov_payload: bytes) -> float | None:
    idx = 0
    total = len(moov_payload)
    while idx + 8 <= total:
        size = struct.unpack(">I", moov_payload[idx : idx + 4])[0]
        box_type = moov_payload[idx + 4 : idx + 8]
        if size < 8 or idx + size > total:
            break
        if box_type == b"mvhd":
            body = moov_payload[idx + 8 : idx + size]
            if len(body) >= 20:
                version = body[0]
                if version == 0 and len(body) >= 20:
                    timescale, duration = struct.unpack(">II", body[12:20])
                    if timescale > 0:
                        return round(duration / timescale, 2)
                elif version == 1 and len(body) >= 32:
                    timescale, duration = struct.unpack(">IQ", body[20:32])
                    if timescale > 0:
                        return round(duration / timescale, 2)
        idx += size
    return None


def _require_ffmpeg() -> str:
    exe = resolve_ffmpeg_executable()
    if not exe:
        raise ProviderExecutionError(
            "FFmpeg is not available on this server for multi-clip video joining. Reserved credits refunded."
        )
    return exe


def extract_last_frame_png(video_bytes: bytes) -> bytes:
    """
    Extract the final frame of an MP4 clip as PNG bytes on ephemeral temp disk,
    so Clip 2 can seamlessly continue from Clip 1 without slowing down or looping.
    """
    ffmpeg_exe = _require_ffmpeg()
    if len(video_bytes) < 64:
        raise ProviderExecutionError("First video clip returned invalid MP4 bytes.")

    with tempfile.TemporaryDirectory(prefix="novavideo_lastframe_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        clip_path = tmp_path / "clip1.mp4"
        frame_path = tmp_path / "last_frame.png"
        clip_path.write_bytes(video_bytes)

        # Primary fast reverse-seek extraction
        cmd_fast = [
            ffmpeg_exe,
            "-y",
            "-sseof",
            "-0.15",
            "-i",
            "clip1.mp4",
            "-update",
            "1",
            "-frames:v",
            "1",
            "-f",
            "image2",
            "last_frame.png",
        ]
        res = subprocess.run(
            cmd_fast,
            cwd=tmp_dir,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if not frame_path.is_file() or frame_path.stat().st_size == 0:
            # Safe fallback for tiny or non-standard clips
            cmd_fallback = [
                ffmpeg_exe,
                "-y",
                "-i",
                "clip1.mp4",
                "-frames:v",
                "1",
                "-f",
                "image2",
                "last_frame.png",
            ]
            res = subprocess.run(
                cmd_fallback,
                cwd=tmp_dir,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

        if res.returncode != 0 or not frame_path.is_file() or frame_path.stat().st_size == 0:
            err_tail = (res.stderr or "").strip().splitlines()[-1:] or ["Unknown ffmpeg error"]
            raise ProviderExecutionError(
                f"Failed to extract final frame from Clip 1: {err_tail[0][:180]}"
            )

        raw_png = frame_path.read_bytes()

    try:
        with Image.open(BytesIO(raw_png)) as img:
            img.verify()
        with Image.open(BytesIO(raw_png)) as clean_img:
            rgb = clean_img.convert("RGB")
            buf = BytesIO()
            rgb.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProviderExecutionError("Extracted last frame from Clip 1 is not a valid image.") from exc


def join_mp4_clips(
    clip1_bytes: bytes,
    clip2_bytes: bytes,
    *,
    target_width: int | None = None,
    target_height: int | None = None,
) -> tuple[bytes, float | None]:
    """
    Concatenate two matching MP4 clips sequentially into a single MP4.
    Uses `-c copy` stream remuxing first to stay well under Render Free's 512 MB RAM cap,
    and falls back to single-threaded ultrafast libx264 normalization only if streams differ.
    """
    ffmpeg_exe = _require_ffmpeg()

    with tempfile.TemporaryDirectory(prefix="novavideo_join_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        clip1_path = tmp_path / "clip1.mp4"
        clip2_path = tmp_path / "clip2.mp4"
        concat_path = tmp_path / "concat.txt"
        out_path = tmp_path / "joined.mp4"

        clip1_path.write_bytes(clip1_bytes)
        clip2_path.write_bytes(clip2_bytes)
        concat_path.write_text("file 'clip1.mp4'\nfile 'clip2.mp4'\n", encoding="utf-8")

        # Pass 1: fast low-memory concat stream copy (~20-40 MB RAM)
        cmd_copy = [
            ffmpeg_exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            "concat.txt",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            "joined.mp4",
        ]
        res_copy = subprocess.run(
            cmd_copy,
            cwd=tmp_dir,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )

        joined_bytes: bytes | None = None
        if res_copy.returncode == 0 and out_path.is_file() and out_path.stat().st_size >= 1024:
            candidate = out_path.read_bytes()
            if b"ftyp" in candidate[:64]:
                joined_bytes = candidate

        # Pass 2: low-RAM single-thread normalize fallback if stream params mismatch
        if joined_bytes is None:
            w = max(64, int(target_width or 832))
            h = max(64, int(target_height or 480))
            filter_complex = (
                f"[0:v]fps=16,scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[v0];"
                f"[1:v]fps=16,scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[v1];"
                "[v0][v1]concat=n=2:v=1:a=0[outv]"
            )
            cmd_reencode = [
                ffmpeg_exe,
                "-y",
                "-threads",
                "1",
                "-i",
                "clip1.mp4",
                "-i",
                "clip2.mp4",
                "-filter_complex",
                filter_complex,
                "-map",
                "[outv]",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "24",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "joined.mp4",
            ]
            res_enc = subprocess.run(
                cmd_reencode,
                cwd=tmp_dir,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            if (
                res_enc.returncode != 0
                or not out_path.is_file()
                or out_path.stat().st_size < 1024
            ):
                err_tail = (
                    (res_enc.stderr or res_copy.stderr or "").strip().splitlines()[-1:]
                    or ["FFmpeg concat failed"]
                )
                raise ProviderExecutionError(
                    f"Failed to join generated video clips: {err_tail[0][:180]}"
                )
            joined_bytes = out_path.read_bytes()

    if len(joined_bytes) < 1024 or (b"ftyp" not in joined_bytes[:64]):
        raise ProviderExecutionError("Joined video output is not a valid MP4 stream.")

    parsed_duration = _parse_mp4_duration_seconds(joined_bytes)
    return joined_bytes, parsed_duration
