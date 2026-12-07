"""Exercise the Telegram payloads and real FFmpeg conversion with offline provider doubles."""
import io
import shutil
import subprocess
import sys
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from test_command_catalog import load_definitions


class VoiceCommandsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ffmpeg = shutil.which("ffmpeg")
        self.notes = Mock()
        self.say = AsyncMock()
        self.ns = load_definitions("handle_pack_command", "_TR_LANGS", "_pk_target_text")
        self.ns.update(time=time, subprocess=subprocess, _pk_note=self.notes, _pk_say=self.say,
                       _pk_ffmpeg=lambda: self.ffmpeg, _pk_have=lambda *unused: None)
        self.bot = SimpleNamespace(send_voice=AsyncMock(), send_audio=AsyncMock())
        self.msg = SimpleNamespace(reply_to_message=None)
        self.media = io.BytesIO()
        with wave.open(self.media, "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(b"\0\0" * 1600)

    async def command(self, name, arg):
        await self.ns["handle_pack_command"](self.bot, self.msg, 1, None, 1, name, arg, "")

    async def test_translation_uses_explicit_text_and_target(self):
        self.msg.reply_to_message = SimpleNamespace(text="old text", caption=None, message_id=42)
        translator = Mock()
        translator.return_value.translate.return_value = "hello"
        with patch.dict(sys.modules, {"deep_translator": SimpleNamespace(GoogleTranslator=translator)}):
            await self.command("tr", "английский привет")
        translator.assert_called_once_with(source="auto", target="en")
        translator.return_value.translate.assert_called_once_with("привет")
        self.assertIn("hello", self.say.await_args.args[-1])

    async def test_tts_is_a_voice_even_with_no_encoder(self):
        self.ns["_pk_ffmpeg"] = lambda: None
        synth = Mock()
        synth.return_value.write_to_fp.side_effect = lambda dest: dest.write(b"synthetic mp3")
        telegram = SimpleNamespace(BufferedInputFile=lambda data, name: (data, name))
        with patch.dict(sys.modules, {"gtts": SimpleNamespace(gTTS=synth), "aiogram.types": telegram}):
            await self.command("tts", "en hello")
        self.bot.send_audio.assert_not_called()
        self.assertEqual(self.bot.send_voice.await_args.kwargs["voice"], (b"synthetic mp3", "voice.mp3"))

    async def test_ffmpeg_produces_playable_opus_voice_and_recognizer_pcm(self):
        if not self.ffmpeg:
            self.skipTest("FFmpeg is required for this conversion test")
        synth = Mock()
        synth.return_value.write_to_fp.side_effect = lambda dest: dest.write(self.media.getvalue())
        telegram = SimpleNamespace(BufferedInputFile=lambda data, name: (data, name))
        with patch.dict(sys.modules, {"gtts": SimpleNamespace(gTTS=synth), "aiogram.types": telegram}):
            await self.command("tts", "ru пример")
        ogg, name = self.bot.send_voice.await_args.kwargs["voice"]
        self.assertEqual(name, "voice.ogg")
        self.assertTrue(ogg.startswith(b"OggS"))
        self.assertIn(b"OpusHead", ogg)
        async def download(file_id, destination, timeout):
            destination.write(ogg)
        self.bot.download = download
        self.msg.reply_to_message = SimpleNamespace(voice=SimpleNamespace(duration=1, file_size=len(ogg), file_id="voice"), message_id=5)
        recognizer = Mock()
        recognizer.recognize_google.return_value = "hello"
        audio_data = Mock()
        fake_sr = SimpleNamespace(Recognizer=lambda: recognizer, AudioData=audio_data, UnknownValueError=ValueError)
        with patch.dict(sys.modules, {"speech_recognition": fake_sr}):
            await self.command("stt", "en")
        pcm, rate, width = audio_data.call_args.args
        self.assertEqual((len(pcm), rate, width), (3200, 16000, 2))
        recognizer.recognize_google.assert_called_once_with(audio_data.return_value, language="en-US")
        self.assertIn("hello", self.say.await_args.args[-1])
