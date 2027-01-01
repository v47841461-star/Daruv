"""Bounded translation and voice helpers. Optional providers are loaded on demand.

These three commands send explicitly selected text/audio to Google. No source or
result is persisted here. Network and codec errors are translated by the bot
without logging provider payloads or request URLs.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import subprocess
import time
from io import BytesIO
from urllib.parse import quote_plus

from daruv_commands import valid_user_text

LANGUAGES = {
    "ru": "ru-RU", "en": "en-US", "de": "de-DE", "fr": "fr-FR", "es": "es-ES",
    "it": "it-IT", "pt": "pt-PT", "tr": "tr-TR", "uk": "uk-UA", "pl": "pl-PL",
    "ja": "ja-JP", "ko": "ko-KR", "ar": "ar-SA", "zh": "zh-CN", "cs": "cs-CZ", "nl": "nl-NL",
}
_ALIASES = {
    "англ": "en", "английский": "en", "рус": "ru", "русский": "ru",
    "нем": "de", "немецкий": "de", "французский": "fr", "испанский": "es",
    "итальянский": "it", "турецкий": "tr", "польский": "pl", "укр": "uk",
    "португальский": "pt", "арабский": "ar", "чешский": "cs", "нидерландский": "nl",
    "голландский": "nl", "англ.": "en", "рус.": "ru", "нем.": "de",
    "украинский": "uk", "японский": "ja", "китайский": "zh", "корейский": "ko",
    **{locale.casefold(): code for code, locale in LANGUAGES.items()},
}
MAX_SECONDS = 75
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_OUTPUT_BYTES = 5 * 1024 * 1024
_SAMPLES = 16_000
_BYTE_RATE = 2 * _SAMPLES
_STT_ENDPOINT = "https://www.google.com/speech-api/v2/recognize"
_TRANSLATE_HOST = "https://translate.google.com"


class InputError(ValueError):
    """A public hint with no user-provided details."""


class RecordingBuffer(BytesIO):
    """Enforce size on streamed chunks too, even when file_size is missing."""

    def write(self, data):
        if self.tell() + len(data) > MAX_FILE_BYTES:
            raise InputError("Нужна запись до 20 МБ.")
        return super().write(data)


def _language(token: str) -> str:
    key = token.casefold()
    return _ALIASES.get(key, key)


def speech_language(arg: str) -> str:
    selected = _language(arg.strip())
    if selected and selected not in LANGUAGES:
        raise InputError("Укажи язык записи. Например, .stt ru, .stt en или .stt de.")
    return selected


def text_input(name: str, arg: str, reply: str) -> tuple[str, str]:
    """An explicit argument wins over any reply. A language alone selects the reply."""
    parts = arg.strip().split(maxsplit=1)
    first = _language(parts[0]) if parts else ""
    lang = first if first in LANGUAGES else ""
    if first == "--":
        # Literal input for phrases beginning with language codes ("it", "de", ...).
        text = parts[1] if len(parts) == 2 else ""
    elif lang:
        text = parts[1] if len(parts) == 2 else reply.strip()
    else:
        text = arg.strip() or reply.strip()
    if not text:
        example = ".tr en Привет" if name == "tr" else ".tts Привет!"
        raise InputError(f"Добавь текст или ответь на сообщение. Например, {example}")
    limit = 2000 if name == "tr" else 500
    if len(text) > limit:
        raise InputError(f"В тексте больше {limit} знаков. Раздели его на части, чтобы ничего не потерять.")
    if not valid_user_text(text):
        raise InputError("В тексте есть непечатные знаки. Введи текст ещё раз.")
    if not lang:
        cyrillic = len(re.findall("[а-яёіїєґ]", text.casefold()))
        if name == "tr":
            lang = "en" if cyrillic * 2 > sum(ch.isalpha() for ch in text) else "ru"
        else:
            scripts = (("[іїєґ]", "uk"), ("[а-яё]", "ru"), ("[ぁ-ヿ]", "ja"),
                       ("[가-힣]", "ko"), ("[一-鿿]", "zh"), ("[\u0600-\u06ff]", "ar"))
            lang = next((code for pattern, code in scripts if re.search(pattern, text.casefold())), "en")
    return lang, text


async def _fetch(session, path: str, limit: int, *, params=None, data=None, headers=None) -> bytes:
    """Fixed HTTPS origin with normal certificate verification and no redirects."""
    async with session.request(
        "GET" if data is None else "POST", _TRANSLATE_HOST + path, params=params, data=data,
        headers=headers, allow_redirects=False, ssl=True,
    ) as response:
        if response.status != 200:
            raise RuntimeError("voice service unavailable")
        body = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            if len(body) + len(chunk) > limit:
                raise ValueError("oversized voice response")
            body.extend(chunk)
        return bytes(body)


def _session():
    import aiohttp
    timeout = aiohttp.ClientTimeout(total=12, connect=5, sock_read=8)
    return aiohttp.ClientSession(timeout=timeout, cookie_jar=aiohttp.DummyCookieJar())


def _translation_request(text: str, lang: str) -> dict[str, str]:
    from deep_translator import GoogleTranslator
    translator = GoogleTranslator(source="auto", target="zh-CN" if lang == "zh" else lang)
    return {"sl": translator.source, "tl": translator.target, "q": text}


def _translation_response(body: bytes) -> str:
    from bs4 import BeautifulSoup
    element = BeautifulSoup(body.decode("utf-8"), "html.parser").select_one("div.result-container, div.t0")
    if element is None:
        raise ValueError("no translation")
    for br in element.find_all("br"):
        br.replace_with("\n")
    result = element.get_text().strip()
    if not valid_user_text(result):
        raise ValueError("no translation")
    return result


def _translation_chunks(text: str):
    """Bound the encoded URL, preserving characters and original whitespace.

    One Cyrillic character can take six bytes on the wire. A valid 2,000-char
    command can exceed the typical 8 KiB request line even with no long words.
    """
    while len(quote_plus(text)) > 6000:
        budget = 6000
        boundary = None
        for index, ch in enumerate(text):
            budget -= len(quote_plus(ch))
            if budget < 0:
                break
            if ch.isspace() and budget < 2400:
                boundary = index
        cut = boundary if boundary is not None else index
        chunk, rest = text[:cut].rstrip(), text[cut:].lstrip()
        yield chunk, text[len(chunk):len(text)-len(rest)]
        text = rest
    if text:
        yield text, ""


async def translate(text: str, lang: str) -> str:
    # deep-translator 1.11's translate() has no socket timeout. Keep language
    # validation but use the same mobile HTML endpoint via bounded transport.
    parts = []
    async with _session() as session:
        for chunk, separator in _translation_chunks(text):
            params = await asyncio.to_thread(_translation_request, chunk, lang)
            body = await _fetch(session, "/m", 1_000_000, params=params)
            parts.append(await asyncio.to_thread(_translation_response, body))
            parts.append(separator)
    return "".join(parts)


def _tts_request(text: str, lang: str):
    from gtts import gTTS
    engine = gTTS(text=text, lang="zh-CN" if lang == "zh" else lang, lang_check=False)
    headers = {**engine.GOOGLE_TTS_HEADERS, "Referer": _TRANSLATE_HOST + "/"}
    try:
        return engine.get_bodies(), headers, engine.GOOGLE_TTS_RPC
    except AssertionError as exc:
        raise InputError("Не нашёл слов для озвучки. Добавь короткую фразу.") from exc


def _audio_response(body: bytes, rpc: str) -> bytes:
    """The batch endpoint returns a sequence of JSON lines and length markers."""
    for line in body.splitlines():
        line = line.lstrip()
        if not line.startswith(b"["):
            continue
        for entry in json.loads(line):
            if (not isinstance(entry, list) or len(entry) < 3 or entry[1] != rpc
                    or not isinstance(entry[2], str) or not entry[2]):
                continue
            frame = json.loads(entry[2])
            if not isinstance(frame, list) or not frame or not isinstance(frame[0], str):
                continue
            audio = base64.b64decode(frame[0], validate=True)
            if audio:
                return audio
    raise ValueError("empty audio response")


async def synthesize(text: str, lang: str) -> bytes:
    # gTTS 2.5.4's stream() explicitly disables certificate checks. Reuse its
    # tokenization and request body generation, always validating TLS here.
    parts, headers, rpc = await asyncio.to_thread(_tts_request, text, lang)
    if not parts or len(parts) > 16:
        raise InputError("Не удалось озвучить фразу. Попробуй более короткий текст.")
    audio = bytearray()
    async with _session() as session:
        for part in parts:
            body = await _fetch(
                session, "/_/TranslateWebserverUi/data/batchexecute", 2_000_000,
                data=part.encode("utf-8"), headers=headers,
            )
            audio.extend(_audio_response(body, rpc))
            if len(audio) > MAX_OUTPUT_BYTES:
                raise InputError("Голосовое получилось слишком длинным. Раздели текст на части.")
    return bytes(audio)


def _transcode(ffmpeg: str, data: bytes, args: list[str], duration: str) -> bytes:
    # Explicit pipe-only protocols keep ffmpeg from following embedded file
    # or network references in an attachment. No source is written to disk.
    command = [
        ffmpeg, "-nostdin", "-loglevel", "error", "-protocol_whitelist", "pipe",
        "-threads", "1", "-i", "pipe:0", "-map", "0:a:0", "-vn", "-t", duration,
        *args, "pipe:1",
    ]
    proc = subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=20, check=True)
    if not proc.stdout:
        raise ValueError("empty audio")
    return proc.stdout


def as_voice(mp3: bytes, ffmpeg: str | None) -> tuple[bytes, str]:
    if ffmpeg:
        try:
            audio = _transcode(ffmpeg, mp3, ["-c:a", "libopus", "-b:a", "48k", "-f", "ogg"], "300")
            return audio, "voice.ogg"
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    # Telegram also accepts MP3 voice notes.
    return mp3, "voice.mp3"


def _quiet_split(pcm: bytes) -> int:
    width = _BYTE_RATE // 10
    start, end = 22 * _BYTE_RATE, 28 * _BYTE_RATE
    # The high byte of signed little-endian PCM gives a cheap volume estimate.
    # Break ties near 25 s to avoid an extra request for a 75 s recording.
    def energy(pos):
        amplitude = sum(min(b, 256 - b) for b in pcm[pos+1:pos+width:2])
        return amplitude, abs(pos - 25 * _BYTE_RATE)
    return min(range(start, end, width), key=energy) + width // 2


def _segments(pcm: bytes):
    """Prefer a short quiet gap around 25 seconds over cutting through speech."""
    while len(pcm) > _BYTE_RATE * 29:
        split = _quiet_split(pcm)
        yield pcm[:split]
        pcm = pcm[split:]
    if pcm:
        yield pcm


def _best_alternative(result) -> tuple[float, str]:
    choices = []
    if not isinstance(result, dict) or not isinstance(result.get("alternative"), list):
        return 0.0, ""
    for item in result["alternative"]:
        if isinstance(item, dict) and isinstance(item.get("transcript"), str):
            text = item["transcript"].strip()
            if valid_user_text(text):
                score = item.get("confidence")
                if type(score) not in (int, float) or not 0 <= score <= 1:
                    score = 0.5
                choices.append((float(score), text))
    return max(choices, default=(0.0, ""), key=lambda item: item[0])


def recognize(data: bytes, ffmpeg: str, lang: str) -> str:
    import speech_recognition as sr

    pcm = _transcode(ffmpeg, data, ["-f", "s16le", "-ar", str(_SAMPLES), "-ac", "1"], str(MAX_SECONDS + 1))
    if len(pcm) > _BYTE_RATE * (MAX_SECONDS + 0.1):
        raise InputError("Нужна запись до 75 секунд.")
    rec = sr.Recognizer()
    rec.operation_timeout = 9
    deadline = time.monotonic() + 40
    transcript = []
    for chunk in _segments(pcm):
        audio = sr.AudioData(chunk, _SAMPLES, 2)
        best, words, choice = 0.0, "", ""
        for candidate in ([lang] if lang else ["ru", "en"]):
            if time.monotonic() >= deadline:
                raise TimeoutError("speech deadline")
            try:
                # The library's default endpoint uses HTTP. Never fall back to it.
                result = rec.recognize_google(
                    audio, language=LANGUAGES[candidate], endpoint=_STT_ENDPOINT, show_all=True,
                )
            except sr.UnknownValueError:
                continue
            score, text = _best_alternative(result)
            if text and (not words or score > best):
                best, words, choice = score, text, candidate
            if best >= 0.75:
                break
        if choice and not lang:
            lang = choice
        transcript.append(words)
    if not any(transcript):
        raise InputError("Не удалось разобрать речь. Попробуй указать язык, например .stt en.")
    return " ".join(segment or "[неразборчиво]" for segment in transcript)
