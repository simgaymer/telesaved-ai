"""Browser-playable copies of videos that browsers can't decode.

TeleSaved archives the original Telegram file untouched. Some of those originals, mostly HEVC
(H.265) phone recordings, play only their audio in Firefox and in Chrome without hardware HEVC
support. For those videos TeleSaved can keep a second, browser-friendly copy: H.264 video and
AAC audio in an MP4 with the index at the front, so playback starts before the download ends.

The original stays the archived file. Downloads, hashing, migration and AI analysis all use the
original. The copy exists only so a browser can show the picture, and can be rebuilt at any time,
so it lives in its own cache folder (``<base_path>/playback-copies``). The copy is named after a
hash of the video's library path, which keeps names short and free of path characters.

This module holds the pure parts: settings, decisions, ffmpeg command lines and encoder
detection. app.py owns the queue, the routes and the job.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import threading
import time

logger = logging.getLogger("telesaved")

PLAYBACK_DIR_NAME = "playback-copies"
MODES = ("off", "incompatible", "all")
ENCODERS = ("auto", "libx264", "h264_nvenc", "h264_qsv", "h264_vaapi")
HARDWARE_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_vaapi")
DEFAULT_SETTINGS = {
    # Only videos the browser can't (or can't always) decode get a copy.
    "mode": "incompatible",
    "encoder": "auto",
    # x264 CRF / NVENC CQ / QSV global_quality / VAAPI QP. Lower is better quality and bigger.
    "quality": 23,
}
QUALITY_MIN, QUALITY_MAX = 16, 35
# Longest side of the copy. 1920 keeps 1080p (landscape or portrait) and shrinks 4K.
MAX_LONG_SIDE = 1920
DEFAULT_VAAPI_DEVICE = "/dev/dri/renderD128"
ENCODE_TIMEOUT_SECONDS = 6 * 60 * 60


def normalize_settings(raw) -> dict:
    """Settings as stored under settings.json's ``playback_copies``, with bad values replaced."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_SETTINGS)
    mode = str(raw.get("mode", out["mode"])).strip().lower()
    out["mode"] = mode if mode in MODES else DEFAULT_SETTINGS["mode"]
    encoder = str(raw.get("encoder", out["encoder"])).strip().lower()
    out["encoder"] = encoder if encoder in ENCODERS else DEFAULT_SETTINGS["encoder"]
    try:
        out["quality"] = max(QUALITY_MIN, min(int(raw.get("quality", out["quality"])), QUALITY_MAX))
    except (TypeError, ValueError):
        out["quality"] = DEFAULT_SETTINGS["quality"]
    return out


def needs_copy(mode: str, browser_support: str) -> bool:
    """Whether a video with this browser support rating should get a playback copy."""
    if browser_support == "none":   # no video stream: nothing to show
        return False
    if mode == "all":
        return True
    if mode == "incompatible":
        return browser_support in ("limited", "unsupported")
    return False


def copy_name(rel_path: str) -> str:
    digest = hashlib.sha256(str(rel_path).encode("utf-8")).hexdigest()[:40]
    return f"{digest}.mp4"


def copy_path(playback_dir: str, rel_path: str) -> str:
    return os.path.join(playback_dir, copy_name(rel_path))


def copy_is_fresh(copy_abs: str, source_abs: str) -> bool:
    """A copy is usable when it exists, isn't empty and is newer than the original."""
    try:
        st = os.stat(copy_abs)
    except OSError:
        return False
    if st.st_size <= 0:
        return False
    try:
        return st.st_mtime >= os.stat(source_abs).st_mtime
    except OSError:
        return True   # original gone: the copy is still what we have


def _scale_filter() -> str:
    # Shrink so the longest side is at most MAX_LONG_SIDE, never enlarge, keep even sizes (H.264
    # 4:2:0 needs them). The quotes protect the commas from ffmpeg's filter-graph parser.
    m = MAX_LONG_SIDE
    return (f"scale=w='if(gte(iw,ih),trunc(min({m},iw)/2)*2,-2)'"
            f":h='if(gte(iw,ih),-2,trunc(min({m},ih)/2)*2)'")


def build_ffmpeg_command(source_abs: str, output_abs: str, encoder: str, quality: int,
                         vaapi_device: str = DEFAULT_VAAPI_DEVICE) -> list:
    """The ffmpeg command that writes a browser-playable MP4 of source_abs to output_abs."""
    q = str(int(quality))
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    scale = _scale_filter()
    if encoder == "h264_vaapi":
        cmd += ["-vaapi_device", vaapi_device]
    elif encoder == "h264_qsv":
        cmd += ["-init_hw_device", "qsv=hw", "-filter_hw_device", "hw"]
    cmd += ["-i", source_abs, "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn"]
    if encoder == "h264_nvenc":
        cmd += ["-vf", f"{scale},format=yuv420p", "-c:v", "h264_nvenc", "-preset", "p4",
                "-rc", "vbr", "-cq", q, "-b:v", "0", "-profile:v", "high"]
    elif encoder == "h264_qsv":
        cmd += ["-vf", f"{scale},format=nv12,hwupload=extra_hw_frames=64", "-c:v", "h264_qsv",
                "-global_quality", q, "-profile:v", "high"]
    elif encoder == "h264_vaapi":
        cmd += ["-vf", f"{scale},format=nv12,hwupload", "-c:v", "h264_vaapi", "-qp", q,
                "-profile:v", "high"]
    else:
        cmd += ["-vf", f"{scale},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", q, "-profile:v", "high"]
    cmd += ["-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-movflags", "+faststart", "-f", "mp4", output_abs]
    return cmd


def _niced(cmd: list) -> list:
    """Run encodes at low CPU priority so the web interface and downloads stay responsive."""
    if os.name == "posix" and shutil.which("nice"):
        return ["nice", "-n", "10"] + cmd
    return cmd


def encoder_env(encoder: str) -> dict:
    env = dict(os.environ)
    # The service sets CUDA_VISIBLE_DEVICES= (empty) so PyTorch stays on the CPU. That also hides
    # the GPU from NVENC, so drop it for the encoder process only.
    if encoder == "h264_nvenc" and not env.get("CUDA_VISIBLE_DEVICES"):
        env.pop("CUDA_VISIBLE_DEVICES", None)
    return env


def _probe_encoder(encoder: str, vaapi_device: str) -> bool:
    """Encode a fraction of a second of a black test picture with this encoder."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
    if encoder == "h264_vaapi":
        if not os.path.exists(vaapi_device):
            return False
        cmd += ["-vaapi_device", vaapi_device]
    elif encoder == "h264_qsv":
        cmd += ["-init_hw_device", "qsv=hw", "-filter_hw_device", "hw"]
    cmd += ["-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.2"]
    if encoder == "h264_vaapi":
        cmd += ["-vf", "format=nv12,hwupload"]
    elif encoder == "h264_qsv":
        cmd += ["-vf", "format=nv12,hwupload=extra_hw_frames=64"]
    else:
        cmd += ["-vf", "format=yuv420p"]
    cmd += ["-c:v", encoder, "-f", "null", "-"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=encoder_env(encoder))
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


_detect_lock = threading.Lock()
_detected: dict = {}


def detect_encoders(vaapi_device: str = DEFAULT_VAAPI_DEVICE, refresh: bool = False) -> dict:
    """{encoder: works} for every encoder, tested once per process (or again with refresh)."""
    with _detect_lock:
        if _detected and not refresh:
            return dict(_detected)
        found = {"libx264": _probe_encoder("libx264", vaapi_device)}
        for encoder in HARDWARE_ENCODERS:
            found[encoder] = _probe_encoder(encoder, vaapi_device)
        _detected.clear()
        _detected.update(found)
        logger.info("Playback copy encoders: %s", ", ".join(e for e, ok in found.items() if ok) or "none")
        return dict(found)


def resolve_encoder(choice: str, available: dict) -> str:
    """The encoder to use for a setting of choice ('auto' picks the first working hardware one)."""
    if choice != "auto":
        return choice
    for encoder in HARDWARE_ENCODERS:
        if available.get(encoder):
            return encoder
    return "libx264"


def make_copy(source_abs: str, output_abs: str, encoder: str, quality: int,
              vaapi_device: str = DEFAULT_VAAPI_DEVICE, timeout: int = ENCODE_TIMEOUT_SECONDS) -> dict:
    """Write the playback copy, atomically. A failed hardware encode is retried once with libx264,
    because hardware encoders reject some inputs (10-bit, odd pixel formats) that x264 accepts."""
    os.makedirs(os.path.dirname(output_abs), exist_ok=True)
    tmp = output_abs + ".part"
    attempts = [encoder] + (["libx264"] if encoder != "libx264" else [])
    last_error = ""
    for attempt in attempts:
        started = time.monotonic()
        cmd = _niced(build_ffmpeg_command(source_abs, tmp, attempt, quality, vaapi_device))
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                                    env=encoder_env(attempt))
            ok = result.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0
            last_error = "" if ok else (result.stderr or result.stdout or "ffmpeg failed").strip()[-400:]
        except subprocess.TimeoutExpired:
            ok, last_error = False, f"ffmpeg took longer than {timeout} s"
        except OSError as e:
            ok, last_error = False, str(e)
        if ok:
            os.replace(tmp, output_abs)
            return {"encoder": attempt, "seconds": round(time.monotonic() - started, 1),
                    "size": os.path.getsize(output_abs)}
        try:
            os.remove(tmp)
        except OSError:
            pass
        if attempt != "libx264":
            logger.warning("Playback copy with %s failed, retrying with libx264: %s", attempt, last_error)
    raise RuntimeError(last_error or "ffmpeg failed")


def cache_usage(playback_dir: str) -> dict:
    count = 0
    total = 0
    try:
        with os.scandir(playback_dir) as entries:
            for entry in entries:
                if entry.is_file() and entry.name.endswith(".mp4"):
                    count += 1
                    total += entry.stat().st_size
    except FileNotFoundError:
        pass
    return {"copies": count, "bytes": total}


def remove_orphans(playback_dir: str, indexed_paths) -> int:
    """Delete copies (and leftover .part files) that belong to no indexed video."""
    keep = {copy_name(p) for p in indexed_paths}
    removed = 0
    try:
        with os.scandir(playback_dir) as entries:
            names = [e.name for e in entries if e.is_file()]
    except FileNotFoundError:
        return 0
    for name in names:
        base = name[:-len(".part")] if name.endswith(".mp4.part") else name
        if base in keep:   # includes an encode in progress for an indexed video
            continue
        if base.endswith(".mp4"):
            try:
                os.remove(os.path.join(playback_dir, name))
                removed += 1
            except OSError:
                pass
    return removed
