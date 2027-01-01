"""Provider contracts with the optional libraries installed, always offline."""

import json
import shutil
import unittest
import wave
from html import escape
from importlib.util import find_spec
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, quote_plus, urlsplit

import daruv_voice as voice


class ProviderContracts(unittest.IsolatedAsyncioTestCase):
    def test_source_order_and_literal_mode(self):
        self.assertEqual(voice.text_input("tr", "-- it is raining", "лишнее"), ("ru", "it is raining"))
        self.assertEqual(voice.text_input("tts", "португальский", "Bom dia"), ("pt", "Bom dia"))
        self.assertEqual(voice.speech_language("чешский"), "cs")
        for name in ("tts", "tr"):
            for source in ("", "\u200b", "\ud800", "\x00"):
                with self.subTest(name=name, source=source), self.assertRaises(voice.InputError):
                    voice.text_input(name, source, "")

    def test_long_translation_chunk_boundaries_are_lossless(self):
        for source in ("а" * 2000, "🤝" * 2000, "a" * 2000, ("абв   \n\t🤝" * 250)[:2000].strip()):
            chunks = list(voice._translation_chunks(source))
            self.assertEqual("".join(text + space for text, space in chunks), source)
            self.assertLessEqual(len(chunks), 8)
            self.assertTrue(all(text.strip() and len(quote_plus(text)) <= 6000 for text, _ in chunks))

    @unittest.skipUnless(find_spec("deep_translator"), "optional translation library")
    async def test_real_translation_request_builder_and_html(self):
        source = ("Привет! & <текст>\n" * 120)[:2000].strip()
        requests = []

        async def fetch(session, path, limit, *, params):
            self.assertEqual(path, "/m")
            self.assertEqual(params["sl"], "auto")
            self.assertEqual(params["tl"], "zh-CN")
            self.assertLessEqual(len(quote_plus(params["q"])), 6000)
            requests.append(params["q"])
            content = escape(params["q"]).replace("\n", "<br>")
            return f'<div class="result-container">{content}</div>'.encode()

        with patch.object(voice, "_session", return_value=MagicMock()), \
                patch.object(voice, "_fetch", side_effect=fetch), \
                patch("requests.sessions.Session.send", side_effect=AssertionError("network disabled")):
            self.assertEqual(await voice.translate(source, "zh"), source)
        self.assertGreater(len(requests), 1)
        for key in voice.LANGUAGES:
            with self.subTest(lang=key):
                data = voice._translation_request("Привет", key)
                self.assertEqual(data["tl"], "zh-CN" if key == "zh" else key)

    @unittest.skipUnless(find_spec("gtts"), "optional text-to-speech library")
    async def test_real_gtts_form_and_response_without_sending_audio(self):
        # A fake body exercises the actual gTTS tokenizer and request encoding.
        parts = []

        async def fetch(session, path, limit, *, data, headers):
            self.assertEqual(path, "/_/TranslateWebserverUi/data/batchexecute")
            self.assertEqual(headers["Referer"], "https://translate.google.com/")
            payload = parse_qs(data.decode("utf-8"))
            rpc, parameters, *_ = json.loads(payload["f.req"][0])[0][0]
            text, lang, *_ = json.loads(parameters)
            self.assertEqual(lang, "ru")
            parts.append(text)
            packet = [["wrb.fr", "ignore", None], ["wrb.fr", rpc, json.dumps(["QUJD"])]]
            return b")]}'\n\n102\n" + json.dumps(packet).encode()

        with patch.object(voice, "_session", return_value=MagicMock()), \
                patch.object(voice, "_fetch", side_effect=fetch), \
                patch("requests.sessions.Session.send", side_effect=AssertionError("network disabled")):
            result = await voice.synthesize("Длинная строка для проверки озвучки. " * 7, "ru")
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(0 < len(text) <= 100 for text in parts))
        self.assertEqual(result, b"ABC" * len(parts))

    @unittest.skipUnless(find_spec("speech_recognition"), "optional speech recognition library")
    def test_real_recognition_flac_and_https_contract(self):
        import speech_recognition as sr
        from speech_recognition.recognizers import google

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg and find_spec("imageio_ffmpeg"):
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        if not ffmpeg:
            self.skipTest("optional ffmpeg binary")
        try:
            sr.get_flac_converter()
        except OSError:
            self.skipTest("FLAC converter unavailable for this platform")
        source = BytesIO()
        with wave.open(source, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(16000)
            stream.writeframes(b"\0" * 16000)

        def fake_open(request, timeout):
            uri = urlsplit(request.full_url)
            self.assertEqual((uri.scheme, uri.hostname, uri.path),
                             ("https", "www.google.com", "/speech-api/v2/recognize"))
            self.assertEqual(parse_qs(uri.query)["lang"], ["ru-RU"])
            self.assertTrue(request.data.startswith(b"fLaC"))
            self.assertTrue(0 < timeout <= 9)
            data = {"result": [{"alternative": [{"transcript": "Привет", "confidence": 0.95}]}]}
            return SimpleNamespace(read=lambda: ('{"result":[]}\n' + json.dumps(data)).encode())

        with patch.object(google, "urlopen", side_effect=fake_open) as transport, \
                patch("socket.create_connection", side_effect=AssertionError("network disabled")):
            self.assertEqual(voice.recognize(source.getvalue(), ffmpeg, ""), "Привет")
        transport.assert_called_once()

    def test_invalid_provider_payloads_never_become_part_of_a_message(self):
        alternatives = {"alternative": [
            {"transcript": "Текст", "confidence": None},
            {"transcript": "\u200b", "confidence": 0.99},
            {"transcript": "Другая фраза", "confidence": float("nan")},
            {"transcript": "Ответ", "confidence": 0.9},
        ]}
        self.assertEqual(voice._best_alternative(alternatives), (0.9, "Ответ"))
        for invalid in (None, [], {"alternative": 1}, {"alternative": [{"transcript": 1}]}):
            self.assertEqual(voice._best_alternative(invalid), (0.0, ""))
        with self.assertRaises(ValueError):
            voice._audio_response(b'[["wrb.fr", "voice", "[]"]]', "voice")

    async def test_missing_or_excessive_segments_never_contact_speech_service(self):
        for segments in ([], ["chunk"] * 17):
            with patch.object(voice, "_tts_request", return_value=(segments, {}, "rpc")), \
                    patch.object(voice, "_fetch", AsyncMock()) as transport, self.assertRaises(voice.InputError):
                await voice.synthesize("test", "en")
            transport.assert_not_awaited()
