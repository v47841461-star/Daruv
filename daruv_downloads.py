"""Bounded media helpers for public posts and short-lived video links.

Temporary media stays out of the persistent database, backups and web root.
The Mini App server and bot must run in the same process, as in bot.py.
"""

from __future__ import annotations

import re
import secrets
import shutil
import tempfile
import threading
import time
from io import BytesIO
from pathlib import Path

MAX_FILE = 500 * 1024 * 1024
MAX_TOTAL = 1500 * 1024 * 1024
MAX_PHOTO = 10 * 1024 * 1024
MAX_PHOTO_PIXELS = 16_000_000
MAX_PHOTO_SIDE = 3072
TTL = 30 * 60
_lock = threading.Lock()
_files: dict[str, tuple[Path, float, int]] = {}
_folder = None
_streams = threading.BoundedSemaphore(4)


def prepare_photo(data: bytes) -> bytes | None:
    """Decode public slides locally and emit only a Telegram-compatible JPEG.

    The CDN may serve WebP or AVIF behind a .jpg URL. Never trust its filename,
    MIME type, size fields or EXIF. Reject unreasonable dimensions before loading
    pixels. Flatten transparency and discard metadata when encoding.
    """
    if not data or len(data) > MAX_PHOTO:
        return None
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None

    try:
        # Restrict decoders. In particular, avoid formats handled by shelling
        # out to viewers. AVIF support varies by Pillow build.
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP", "AVIF")) as src:
            w, h = src.size
            if (min(w, h) < 1 or max(w, h) > 8192 or w * h > MAX_PHOTO_PIXELS
                    or max(w, h) > 20 * min(w, h) or getattr(src, "is_animated", False)):
                return None
            src.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE), Image.Resampling.LANCZOS)
            ImageOps.exif_transpose(src, in_place=True)
            if max(src.size) > 20 * min(src.size):
                return None
            if "A" in src.getbands() or "transparency" in src.info:
                rgba = src.convert("RGBA")
                photo = Image.new("RGB", src.size, "white")
                photo.paste(rgba, mask=rgba.getchannel("A"))
            else:
                photo = src.convert("RGB")
        photo.info.clear()
        for quality in (92, 82):
            with BytesIO() as output:
                photo.save(output, format="JPEG", quality=quality)
                if output.tell() <= MAX_PHOTO:
                    return output.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, OverflowError, KeyError):
        return None
    return None


def _cleanup() -> None:
    now = time.monotonic()
    for token, (path, expires, _) in list(_files.items()):
        if expires <= now:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # A stream may still hold the file on platforms such as
                # Windows. Retain it for cleanup, but never serve it again.
                continue
            _files.pop(token, None)


def publish(source: str | Path) -> str:
    global _folder
    path = Path(source)
    if path.is_symlink() or not path.is_file():
        raise ValueError("not a video file")
    size = path.stat().st_size
    ext = path.suffix.lower()
    if not 0 < size <= MAX_FILE or ext not in (".mp4", ".mov", ".webm"):
        raise ValueError("too big")
    with _lock:
        _cleanup()
        if sum(item[2] for item in _files.values()) + size > MAX_TOTAL or len(_files) >= 20:
            raise OSError("Temporary download storage is full")
        if _folder is None:
            _folder = tempfile.TemporaryDirectory(prefix="daruv_video_")
        token = secrets.token_urlsafe(32)
        target = Path(_folder.name) / (token + ext)
        try:
            shutil.move(str(path), str(target))
            target.chmod(0o600)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        _files[token] = (target, time.monotonic() + TTL, size)
        timer = threading.Timer(TTL + 1, _expire)
        timer.daemon = True
        timer.start()
        return token


def _expire() -> None:
    with _lock:
        _cleanup()


def _open_video(token: str):
    """Open under the lock. Client I/O always happens after releasing it."""
    with _lock:
        _cleanup()
        item = _files.get(token)
        if item is None:
            return None
        path, expiry, size = item
        if expiry <= time.monotonic():
            return None
        try:
            return path.open("rb"), path.suffix, size
        except OSError:
            return None


def _range(header: str, size: int) -> tuple[int, int] | None:
    """Parse a single inclusive byte range. No multipart buffering."""
    match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", header, re.IGNORECASE)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start = max(0, size - int(last))
        end = size - 1
    return (start, end) if start <= end else None


def serve(handler, token: str) -> None:
    """No client-controlled path, no in-memory 500 MB allocation, no public listing."""
    if not _streams.acquire(blocking=False):
        return handler._send(503, b"", "text/plain", {"Retry-After": "30"})
    try:
        video = _open_video(token)
        if video is None:
            return handler._send(404, b"", "text/plain")
        fh, ext, size = video
        with fh:
            start, end = 0, size - 1
            header = handler.headers.get("Range")
            if header is not None:
                bounds = _range(header, size)
                if bounds is None:
                    return handler._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                start, end = bounds
            handler.connection.settimeout(30)
            handler.send_response(206 if header else 200)
            handler.send_header("Content-Type", "application/octet-stream")
            handler.send_header("Content-Length", str(end - start + 1))
            handler.send_header("Content-Disposition", f'attachment; filename="daruv-video{ext}"')
            handler.send_header("Cache-Control", "private, no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Referrer-Policy", "no-referrer")
            handler.send_header("Accept-Ranges", "bytes")
            if header:
                handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            handler.end_headers()
            if handler.command == "HEAD":
                return
            fh.seek(start)
            remaining = end - start + 1
            deadline = time.monotonic() + 15 * 60
            while remaining and time.monotonic() < deadline:
                data = fh.read(min(1024 * 1024, remaining))
                if not data:
                    break
                handler.wfile.write(data)
                remaining -= len(data)
            if remaining:
                handler.close_connection = True
    except OSError:
        handler.close_connection = True
    finally:
        _streams.release()
