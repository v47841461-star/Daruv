"""Short-lived, capability-protected downloads for videos too large for cloud Bot API.

Temporary media is deliberately not placed in the persistent database/backups.
The Mini App server and bot must run in the same process, as in bot.py.
"""
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path

MAX_FILE = 500 * 1024 * 1024
MAX_TOTAL = 1500 * 1024 * 1024
TTL = 30 * 60
_lock = threading.Lock()
_files = {}
_folder = None
_streams = threading.BoundedSemaphore(4)


def _cleanup():
    now = time.time()
    for token, (path, expires, size) in list(_files.items()):
        if expires <= now:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            _files.pop(token, None)


def publish(source):
    global _folder
    path = Path(source)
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
        _files[token] = (target, time.time() + TTL, size)
        timer = threading.Timer(TTL + 1, _expire)
        timer.daemon = True
        timer.start()
        return token


def _expire():
    with _lock:
        _cleanup()


def serve(handler, token):
    """No client-controlled path, no in-memory 500 MB allocation, no public listing."""
    if not _streams.acquire(blocking=False):
        return handler._send(503, b"", "text/plain", {"Retry-After": "30"})
    try:
        with _lock:
            _cleanup()
            item = _files.get(token)
            if item is None:
                return handler._send(404, b"", "text/plain")
            path, expiry, size = item
            try:
                fh = path.open("rb")
            except OSError:
                return handler._send(404, b"", "text/plain")
        with fh:
            start, end = 0, size - 1
            header = handler.headers.get("Range")
            if header:
                match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", header)
                if not match or not any(match.groups()):
                    return handler._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                a, b = match.groups()
                if a:
                    start, end = int(a), min(int(b),end) if b else end
                else:
                    start = max(0, size-int(b))
                if start > end:
                    return handler._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
            handler.connection.settimeout(30)
            handler.send_response(206 if header else 200)
            handler.send_header("Content-Type","application/octet-stream")
            handler.send_header("Content-Length",str(end-start+1))
            handler.send_header("Content-Disposition",f'attachment; filename="daruv-video{path.suffix}"')
            handler.send_header("Cache-Control","private, no-store")
            handler.send_header("X-Content-Type-Options","nosniff")
            handler.send_header("Referrer-Policy","no-referrer")
            handler.send_header("Accept-Ranges","bytes")
            if header:
                handler.send_header("Content-Range",f"bytes {start}-{end}/{size}")
            handler.end_headers()
            if handler.command == "HEAD":
                return
            fh.seek(start)
            remaining=end-start+1
            deadline=time.monotonic()+15*60
            while remaining and time.monotonic()<deadline:
                data=fh.read(min(1024*1024,remaining))
                if not data:
                    break
                handler.wfile.write(data)
                remaining-=len(data)
            if remaining:
                handler.close_connection=True
    except (OSError, ConnectionError):
        handler.close_connection=True
    finally:
        _streams.release()
