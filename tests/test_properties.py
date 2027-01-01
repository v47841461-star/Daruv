"""End-to-end invariants for the public commands, without Telegram or HTTP."""

import html
import random
import re
from datetime import UTC, datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

from hypothesis import example, given, settings
from hypothesis import strategies as st

import daruv_commands as tools
import daruv_downloads as downloads
import daruv_inline as inline
import daruv_voice as voice

NOW = datetime(2026, 12, 31, 19, tzinfo=UTC)
CENTS = st.integers(min_value=0, max_value=10**14 - 1)
COMMANDS = sorted(set(tools.ALIASES.values()))
# Make the CI run reproducible. Inputs include platform-invalid text so the
# fallback can be verified before the Telegram serializer sees any of it.
CASES = settings(max_examples=200, derandomize=True, database=None, deadline=None)
MESSAGES = st.one_of(
    st.text(max_size=300),
    st.text(alphabet=" \u200b\n\t<>&\x00\x01\x0b\xa0\u200d\ufffe\ud800аA😎", max_size=200),
    st.sampled_from(["", "   ", "\u202e", "🇷🇺" * 3000, "<i>\n" * 1024, "a" * 4097, "9" * 4096]),
)


def as_input(cents: int, *, grouped: bool = False) -> str:
    integer, fraction = divmod(cents, 100)
    base = f"{integer:,}".replace(",", " ") if grouped else str(integer)
    return f"{base},{fraction:02d}"


def parse_cents(value: str) -> int:
    assert re.fullmatch(r"[0-9 ]+,[0-9]{2}", value)
    return int(value.replace(" ", "").replace(",", ""))


def check_message(body: str) -> None:
    assert len(body.encode("utf-16-le")) <= 7800
    root = ET.fromstring("<response>" + body + "</response>")
    assert all(element.tag in {"response", "b", "i", "code", "blockquote", "tg-spoiler"}
               and not element.attrib for element in root.iter())
    assert "".join(root.itertext()).strip()


@CASES
@given(st.integers(1, 10**14 - 1), st.integers(1, 9999), st.integers(0, 10000), st.booleans())
@example(5, 3, 1000, False)
@example(1, 9999, 10000, True)
@example(10**14 - 1, 1, 10000, True)
def test_split_displayed_shares_equal_the_tipped_total(amount, people, basis_points, grouped):
    bill = as_input(amount, grouped=grouped) + (" ₽" if grouped else "")
    body = tools.render("split", f"{bill} {people} {as_input(basis_points)}%")
    check_message(body)
    expected = amount + (amount * basis_points + 5000) // 10000
    total = re.search(r"Всего <b>([^<]+)</b>", body)
    assert parse_cents(total[1]) == expected
    uniform = re.search(r"По ([0-9 ]+,\d\d) с человека", body)
    if uniform:
        shares = [(people, parse_cents(uniform[1]))]
    else:
        shares = [(int(n), parse_cents(part)) for n, part in re.findall(
            r"(\d+) чел\. × ([0-9 ]+,[0-9]{2})", body,
        )]
        assert len(shares) == 2 and shares[0][1] == shares[1][1] + 1
    assert sum(count for count, _ in shares) == people
    assert sum(count * part for count, part in shares) == expected


@CASES
@given(CENTS, st.integers(0, 10000))
def test_receipt_discount_and_markup_are_displayed_without_float_rounding(amount, basis_points):
    bill = as_input(amount, grouped=True)
    body = tools.render("pct", f"{as_input(basis_points)} % {bill} ₽")
    check_message(body)
    first, discount, markup = body.splitlines()
    share = re.search(r"<b>([^<]+)</b>", first)[1]
    base = Decimal(amount) / 100
    part = base * basis_points / 10_000
    values = (share, discount.partition("→ ")[2], markup.partition("→ ")[2])
    parsed = [Decimal(value.replace(" ", "").replace(",", ".")) for value in values]
    assert parsed == [part, base - part, base + part]


@CASES
@given(st.lists(CENTS, min_size=2, max_size=20), st.booleans())
@example([1, 0, 0, 0], False)
@example([0, 0], False)
@example([150000, 50000], True)
@example([10**14-1] * 19 + [0], True)
def test_debt_displayed_transfers_settle_every_member(paid, grouped):
    participants = [f"Гость-{i} {as_input(amount, grouped=grouped)}" for i, amount in enumerate(paid)]
    body = tools.render("debt", " | ".join(participants))
    check_message(body)
    total = re.search(r"Общие расходы · ([^<]+)</b>", body)
    assert parse_cents(total[1]) == sum(paid)
    transfers = re.findall(r"Гость-(\d+) → Гость-(\d+) · <b>([^<]+)</b>", body)
    assert len(transfers) == body.count(" → ")
    assert len(transfers) < len(paid)
    outcome = paid.copy()
    for first, second, value in transfers:
        payer, recipient, cents = int(first), int(second), parse_cents(value)
        assert 0 <= payer < len(paid) and 0 <= recipient < len(paid)
        assert payer != recipient and cents > 0
        outcome[payer] += cents
        outcome[recipient] -= cents
    assert sum(outcome) == sum(paid)
    assert max(outcome) - min(outcome) <= 1


@CASES
@given(st.integers(-10**10, 10**10), st.integers(-10**10, 10**10))
def test_calculator_keeps_decimal_cents(left, right):
    a, b = Decimal(left) / 100, Decimal(right) / 100
    expression = f"({a})+({b})".replace(".", ",")
    assert Decimal(tools.safe_calc(expression)) == a + b


@CASES
@given(st.integers(-1_000_000, 1_000_000))
def test_cyrillic_second_and_degree_celsius_resolve_from_other_unit(minutes):
    answer = tools.render("convert", f"{minutes * 60} с мин")
    assert f"<b>{minutes:,} мин</b>".replace(",", " ") in answer
    if -273 <= minutes <= 1_000_000:
        assert "°F" in tools.render("convert", f"{minutes} С F")


@CASES
@given(st.sampled_from(COMMANDS), MESSAGES, st.booleans())
@example("clean", "\x00", False)
@example("bin", "\ud800", True)
@example("spoiler", "\u200b", False)
@example("layout", "\ud800", False)
@example("quote", "<i>\u200d</i>", True)
def test_command_returns_valid_telegram_html_or_a_private_hint(command, message, reply):
    try:
        body = tools.render(command, "" if reply else message, reply=message if reply else "",
                            rng=random.Random(6), now=NOW)
    except tools.UsageError as error:
        check_message(tools.usage(command, error))
    else:
        check_message(body)
        assert "\x00" not in body
        assert body not in {"\u200b", "<tg-spoiler>\u200b</tg-spoiler>"}


@CASES
@given(st.sampled_from(COMMANDS), MESSAGES)
@example("spoiler", "Секретное сообщение")
@example("clean", "\ud800")
def test_inline_suggestions_are_bounded_and_never_leak_spoilers(command, message):
    results = inline.suggestions(f".{command} {message}")
    assert len(results) <= 1
    for item in results:
        check_message(item.input_message_content.message_text)
        assert 1 <= len(item.id.encode()) <= 64
        assert item.description and item.description.encode("utf-8")
        assert len(item.title.encode("utf-8")) <= 256
        assert item.input_message_content.link_preview_options.is_disabled
        retry = item.reply_markup.inline_keyboard[0][0].switch_inline_query_current_chat
        assert retry in inline.ROWS[command][4]
        if command == "spoiler":
            assert "Секретное сообщение" not in item.description


@CASES
@given(st.sampled_from(["tr", "tts"]), MESSAGES)
@example("tr", "\ud800")
@example("tts", "\u200b")
def test_voice_rejects_invalid_or_invisible_payloads(name, message):
    try:
        language, payload = voice.text_input(name, message, "")
    except voice.InputError:
        return
    assert language in voice.LANGUAGES
    assert 0 < len(payload) <= (2000 if name == "tr" else 500)
    assert payload.encode()
    assert "\x00" not in payload
    assert payload != "\u200b"


@CASES
@given(st.text(alphabet="БтЖΩ•!За❤✨Ṭą©абвскачать!?<>&abcd1 0ಔ🙂", min_size=1, max_size=60))
def test_utf8_bit_groups_are_lossless_for_text(message):
    clean = message.strip()
    if not clean or set(clean.replace(" ", "")) <= {"0", "1"}:
        return
    bits = ET.fromstring(tools.render("bin", clean)).text
    assert len(bits.split()) == len(clean.encode("utf-8"))
    assert tools.render("bin", bits) == f"<code>{html.escape(clean)}</code>"


@CASES
@given(st.integers(1, downloads.MAX_FILE), st.integers(0, 10**9), st.integers(0, 10**9))
def test_video_range_never_crosses_file_boundary(size, start, end):
    result = downloads._range(f"bytes={start}-{end}", size)
    if start >= size or start > end:
        assert result is None
    else:
        assert result == (start, min(end, size - 1))
