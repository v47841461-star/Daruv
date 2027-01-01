"""Download links and public photo normalization. In-memory fixtures only."""

import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import daruv_downloads as downloads


class PublicSlides(unittest.TestCase):
    @staticmethod
    def picture(fmt="PNG", size=(64, 96), *, mode="RGB", color="pink", **kwargs):
        from PIL import Image

        out = BytesIO()
        Image.new(mode, size, color).save(out, fmt, **kwargs)
        return out.getvalue()

    def test_static_slides_are_bounded_real_jpegs(self):
        from PIL import Image

        Image.init()
        for fmt in ("PNG", "WEBP", "JPEG", "AVIF"):
            if fmt not in Image.SAVE:
                continue
            with self.subTest(fmt=fmt):
                photo = downloads.prepare_photo(self.picture(fmt))
                self.assertTrue(photo.startswith(b"\xff\xd8"))
                self.assertLessEqual(len(photo), downloads.MAX_PHOTO)
                with Image.open(BytesIO(photo)) as result:
                    self.assertEqual(result.format, "JPEG")
                    self.assertEqual(result.mode, "RGB")
                    self.assertEqual(result.size, (64, 96))
                    result.verify()

    def test_orientation_is_applied_but_metadata_does_not_travel(self):
        from PIL import Image

        exif = Image.Exif()
        exif[274] = 6  # Rotate portrait orientation by 90 degrees.
        exif[315] = "private-author-name"
        data = self.picture("JPEG", exif=exif)
        self.assertIn(b"private-author-name", data)
        photo = downloads.prepare_photo(data)
        self.assertNotIn(b"private-author-name", photo)
        with Image.open(BytesIO(photo)) as result:
            self.assertEqual(result.size, (96, 64))
            self.assertFalse(result.getexif())

    def test_transparency_and_sensible_resizing(self):
        from PIL import Image

        transparent = self.picture(mode="RGBA", color=(0, 0, 0, 0))
        with Image.open(BytesIO(downloads.prepare_photo(transparent))) as result:
            self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
        large = self.picture(size=(4096, 1024))
        with Image.open(BytesIO(downloads.prepare_photo(large))) as result:
            self.assertEqual(result.size, (3072, 768))

    def test_reject_fake_or_oversized_and_abnormal_dimensions(self):
        from PIL import Image

        for data in (b"", b"<html>Login</html>", b"<svg></svg>", b"\xff\xd8\xff",
                     self.picture("GIF"), self.picture()[:-100], self.picture(size=(210, 10))):
            with self.subTest(size=len(data)):
                self.assertIsNone(downloads.prepare_photo(data))
        with patch.object(downloads, "MAX_PHOTO", 20):
            self.assertIsNone(downloads.prepare_photo(self.picture()))
        for size in ((0, 50), (50, 0), (0, 0), (4100, 4100), (8193, 500), (10**7, 10**7)):
            with self.subTest(dimensions=size), patch.object(Image, "open") as opened:
                source = opened.return_value.__enter__.return_value
                source.size = size
                self.assertIsNone(downloads.prepare_photo(b"fake"))
                source.thumbnail.assert_not_called()
                source.load.assert_not_called()
        with patch.object(Image, "open", side_effect=Image.DecompressionBombError()):
            self.assertIsNone(downloads.prepare_photo(b"fake"))


class TemporaryVideo(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        vault = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(vault.cleanup)
        self.now = 1000
        self.enterContext(patch.multiple(
            downloads, _files={}, _folder=vault,
            threading=Mock(), time=SimpleNamespace(monotonic=lambda: self.now),
        ))
        self.root = Path(root)
        self.path = self.root / "example.MP4"
        self.data = b"0123456789"
        self.path.write_bytes(self.data)

    def request(self, token, byte_range=None, *, method="GET", fail=False):
        headers = {} if byte_range is None else {"Range": byte_range}
        handler = Mock(command=method, headers=headers, wfile=BytesIO())
        handler.close_connection = False
        if fail:
            handler.wfile = Mock()
            handler.wfile.write.side_effect = BrokenPipeError()
        downloads.serve(handler, token)
        handler.result_headers = dict(call.args for call in handler.send_header.call_args_list)
        return handler

    def test_full_and_head_do_not_disclose_paths_or_token(self):
        token = downloads.publish(self.path)
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        self.assertFalse(self.path.exists())
        path = downloads._files[token][0]
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                request = self.request(token, method=method)
                request.send_response.assert_called_once_with(200)
                self.assertEqual(request.wfile.getvalue(), self.data if method == "GET" else b"")
                headers = request.result_headers
                self.assertNotIn(token, repr(headers))
                self.assertIn('filename="daruv-video.mp4"', headers["Content-Disposition"])
                self.assertEqual(headers["Content-Length"], "10")
                self.assertEqual(headers["Cache-Control"], "private, no-store")
                self.assertEqual(headers["Referrer-Policy"], "no-referrer")
                self.assertEqual(headers["Accept-Ranges"], "bytes")

    def test_partial_response_and_expiry(self):
        token = downloads.publish(self.path)
        file = downloads._files[token][0]
        for raw, first, last in (
            ("bytes=4-", 4, 9), ("Bytes=2-3", 2, 3), ("bytes=-5", 5, 9),
            ("bytes=0-0", 0, 0), ("bytes=4-25", 4, 9), ("bytes=-25", 0, 9),
        ):
            with self.subTest(raw=raw):
                request = self.request(token, raw)
                request.send_response.assert_called_once_with(206)
                self.assertEqual(request.wfile.getvalue(), self.data[first:last+1])
                self.assertEqual(request.result_headers["Content-Range"], f"bytes {first}-{last}/10")
                self.assertEqual(int(request.result_headers["Content-Length"]), last-first+1)
        for raw in ("", "bytes=-", "bytes=10-", "bytes=-0", "bytes=3-1", "bytes=0-1,3-4", "bits=4-5"):
            with self.subTest(raw=raw):
                request = self.request(token, raw)
                request._send.assert_called_once_with(416, b"", "text/plain", {"Content-Range": "bytes */10"})
                self.assertEqual(request.wfile.getvalue(), b"")
        self.now += downloads.TTL
        with patch.object(Path, "unlink", side_effect=PermissionError()):
            self.request(token)._send.assert_called_once_with(404, b"", "text/plain")
        downloads._expire()
        self.assertFalse(file.exists())
        self.assertNotIn(token, downloads._files)
        self.request(token)._send.assert_called_once_with(404, b"", "text/plain")
        self.request("../example.MP4")._send.assert_called_once_with(404, b"", "text/plain")

    def test_capacity_and_disconnects_release_slots(self):
        token = downloads.publish(self.path)
        for _ in range(5):
            request = self.request(token, fail=True)
            self.assertTrue(request.close_connection)
        self.assertEqual(self.request(token).wfile.getvalue(), self.data)
        with patch.object(downloads, "_streams") as streams:
            streams.acquire.return_value = False
            request = self.request(token)
            request._send.assert_called_once_with(503, b"", "text/plain", {"Retry-After": "30"})
            streams.release.assert_not_called()

    def test_size_and_type_checks_before_move(self):
        with patch.object(downloads, "MAX_FILE", 9), self.assertRaises(ValueError):
            downloads.publish(self.path)
        with patch.object(downloads, "MAX_TOTAL", 9), self.assertRaises(OSError):
            downloads.publish(self.path)
        self.assertEqual(self.path.read_bytes(), self.data)
        for name in ("text.txt", "picture.png", "empty.mp4"):
            sample = self.root / name
            sample.write_bytes(self.data if not name.startswith("empty") else b"")
            with self.assertRaises(ValueError):
                downloads.publish(sample)
        link = self.root / "link.mp4"
        try:
            link.symlink_to(self.path)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            downloads.publish(link)
