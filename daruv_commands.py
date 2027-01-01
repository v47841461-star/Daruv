"""Daruv's free chat tools. All transformations are local and stateless.

CATALOG follows the Mini App's schema. The bot derives its accepted names,
examples and help from these same rows. This module never accesses Telegram,
stores messages or reads chat history.
"""
from __future__ import annotations

import ast
import html
import math
import operator
import random
import re
import unicodedata
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Category, syntax, Russian alias, help, ready-to-send examples, Plus flag.
CATALOG = [
    ("tools", ".calc выражение", ".кальк", "Скобки, дроби, степени и функции. Для дробей подойдут точка и запятая.",
     [".calc (450+90)*3", ".calc 2,5 × 4", ".calc sqrt(169) + 2^3", ".calc round(3,14159; 2)"], 0),
    ("tools", ".split сумма люди [чаевые %]", ".чек", "Делит счёт поровну до копейки. Укажи сумму, число людей и по желанию процент чаевых.",
     [".split 1500 4 10", ".split 1000 3", ".split 1 590 ₽ 3 12,5%"], 0),
    ("tools", ".debt имя сумма | имя сумма", ".долги", "Кто кому переводит деньги после общей покупки. Укажи расходы каждого, включая нули.",
     [".debt Аня 900 | Лев 450 | Лиза 0", ".debt Аня 123,50 | Саша 0", ".debt Маша 1 500 ₽ | Лёша 500 | Коля 0"], 0),
    ("tools", ".pct процент сумма", ".процент", "Считает долю, цену со скидкой и цену с наценкой.",
     [".pct 15 2000", ".pct 7,5% 600", ".pct 20% 1 490 ₽"], 0),
    ("tools", ".meet время город | город", ".встреча", "Время созвона в разных городах. Дата относится к первому городу, по умолчанию сегодня.",
     [".meet 19:00 Москва | Токио | Лондон", ".meet 31.12.2027 23:30 UTC+3 | Нью-Йорк"], 0),
    ("tools", ".convert число из в", ".меры", "Переводит длину, площадь, массу, объём, время, скорость, температуру и размер файлов в другие единицы.",
     [".convert 72 км/ч м/с", ".convert 100 F C", ".convert 2,5 часа мин", ".convert 6 соток м²"], 0),
    ("tools", ".focus старт раунды×минуты [перерыв]", ".фокус", "Строит расписание работы с паузами. Все интервалы в минутах. Без уведомлений.",
     [".focus 19:00 3х25 5", ".focus 23:30 2x40 10"], 0),
    ("tools", ".days дата [дата]", ".дни", "Считает календарные дни до даты или между двумя датами. Без года ищет ближайшую дату по Москве.",
     [".days 01.01", ".days 01.03.2027 18.04.2027"], 0),
    ("tools", ".age дата", ".возраст", "Показывает возраст и сколько дней осталось до дня рождения. Даты по Москве.",
     [".age 25.12.2000"], 0),
    ("tools", ".year", ".год", "Сколько года уже прошло по московскому времени.",
     [".year"], 0),
    ("tools", ".rom число", ".рим", "Переводит римские числа в обычные и обратно. Можно от 1 до 3999.",
     [".rom 2027", ".rom MMXXVII"], 0),
    ("txt", ".layout [текст]", ".раскладка", "Исправляет русскую или английскую раскладку. Можно ответить на текст.",
     [".layout Ghbdtn!", ".layout Руддщ"], 0),
    ("txt", ".clean [текст]", ".чисто", "Убирает лишние пробелы, сохраняет абзацы. Можно ответить на текст.",
     [".clean Привет  ,   как  дела ?"], 0),
    ("txt", ".list [пункты]", ".список", "Делает чек-лист без повторов из текста или ответа. Разделяй пункты запятой, новой строкой или |.",
     [".list хлеб, сыр, яблоки", ".list билеты | ключи | паспорт"], 0),
    ("txt", ".words [текст]", ".слова", "Считает слова, знаки и время чтения. Можно ответить на текст.",
     [".words Тише едешь — дальше будешь."], 0),
    ("txt", ".translit [текст]", ".транслит", "Записывает русские слова латиницей. Можно ответить на текст.",
     [".translit Щука и ёжик"], 0),
    ("txt", ".quote [текст]", ".цитата", "Делает карточку с цитатой до 280 знаков. Можно ответить на текст.",
     [".quote Главный план на сегодня — успеть пожить."], 0),
    ("txt", ".spoiler [текст]", ".спойлер", "Прячет текст под спойлером Telegram. Нажми, чтобы прочитать. Можно ответить на текст.",
     [".spoiler Финальный босс — будильник"], 0),
    ("txt", ".morse [текст]", ".морзе", "Переводит русский или английский текст в азбуку Морзе. Можно ответить на текст.",
     [".morse Привет", ".morse SOS"], 0),
    ("txt", ".bin [текст]", ".биты", "Показывает текст байтами UTF-8 или превращает группы из восьми бит обратно в текст.",
     [".bin Да", ".bin 01001000 01101001"], 0),
    ("txt", ".clap [текст]", ".хлоп", "Ставит хлопок после каждого слова. Можно ответить на текст.",
     [".clap Я так и знал"], 0),
    ("txt", ".mock [текст]", ".микс", "Пишет вперемешку большими и маленькими буквами. Можно ответить на текст.",
     [".mock Ладно ещё одну серию"], 0),
    ("fun", ".pick вариант | вариант", ".выбор", "Случайно выбирает из списка. Разделяй варианты знаком |, запятой или словом «или».",
     [".pick кино | каток", ".pick пицца или суши"], 0),
    ("fun", ".teams число имена", ".составы", "Перемешивает участников и делит на равные команды. Для списка в ответе напиши только число команд.",
     [".teams 2 Аня | Лев | Лиза | Макс", ".teams 2 Коля, Вера, Маша, Семён, Тая"], 0),
    ("fun", ".roll [кубики]", ".кубик", "Бросает кубики и складывает очки. 2d6 означает два кубика по шесть граней.",
     [".roll", ".roll 2d6", ".roll 1d20+3"], 0),
    ("fun", ".rand [от] [до]", ".число", "Выбирает целое число в заданном диапазоне. По умолчанию от 1 до 100.",
     [".rand 1 50", ".rand 10"], 0),
    ("fun", ".quiz [тема]", ".квиз", "Загадка на логику, географию или пословицы в эмодзи. Нажми на спойлер для ответа.",
     [".quiz", ".quiz эмодзи", ".quiz логика", ".quiz мир"], 0),
    ("fun", ".story [герой]", ".история", "Сочиняет завязку истории. По очереди добавляйте по одной фразе.",
     [".story", ".story Кот Барсик"], 0),
    ("fun", ".excuse", ".отмазка", "Придумывает нелепую причину опоздания.",
     [".excuse"], 0),
    ("fun", ".tod [правда или действие]", ".правда", "Выдаёт вопрос или задание для игры. Можно выбрать режим.",
     [".tod", ".tod правда", ".tod действие"], 0),
    ("fun", ".compliment", ".комплимент", "Тёплая фраза для собеседника.",
     [".compliment"], 0),
    ("fun", ".wish", ".печенье", "Открывает печенье с шуточным предсказанием.",
     [".wish"], 0),
    ("fun", ".match пара", ".пара", "Шуточная совместимость двух имён или вещей.",
     [".match Я | Будильник", ".match Кофе | Круассан"], 0),
    ("fun", ".rate что", ".оценка", "Дарув в роли очень субъективного жюри. Ставит случайную оценку по десятибалльной шкале.",
     [".rate Идея встать в 6 утра"], 0),
    ("fun", ".hug [подпись]", ".обнять", "Дарув обнимает сердце. Добавь к анимации свою подпись до 100 знаков.",
     [".hug", ".обнять Я рядом", ".hug Ты сегодня молодец!"], 0),
    ("fun", ".kao [эмоция]", ".мордашка", "Присылает текстовую эмоцию. Можно выбрать hug, shrug, flip, happy или love.",
     [".kao", ".kao hug", ".kao shrug"], 0),
]

_ROWS = {row[1].split()[0][1:]: row for row in CATALOG}
SHARE_TITLES = {
    "debt": "Общие расходы", "split": "Счёт на компанию", "meet": "Время встречи",
    "teams": "Составы команд", "pick": "Случайный выбор", "layout": "Исправленная раскладка",
    "focus": "План работы", "pct": "Расчёт процентов", "hug": "Объятия",
}
ALIASES = {alias: name for name, row in _ROWS.items() for alias in ("." + name, row[2])}


class UsageError(ValueError):
    """A safe, user-facing tip. Never include the user's input in exceptions."""


_INVALID_TEXT = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")


def valid_user_text(text: str) -> bool:
    """Keep emoji joiners and marks inside text, reject invisible-only messages."""
    return not _INVALID_TEXT.search(text) and any(unicodedata.category(ch)[0] in "LNPS" for ch in text)


def usage(name: str, error: UsageError) -> str:
    return f"{html.escape(str(error))}\n\nПопробуй <code>{html.escape(_ROWS[name][4][0])}</code>"


def _fmt(value: Decimal, *, money: bool = False) -> str:
    """Display decimal numbers in Russian without introducing float rounding."""
    if not value:
        value = Decimal(0)
    if money:
        return f"{value:,.2f}".replace(",", " ").replace(".", ",")
    integer, _, fraction = f"{value:,f}".partition(".")
    fraction = fraction.rstrip("0")
    return integer.replace(",", " ") + ("," + fraction if fraction else "")


def _plural(value: int | Decimal, one: str, few: str, many: str) -> str:
    """Russian count forms, including fractional quantities."""
    value = abs(value)
    if value != int(value):
        return few
    if 11 <= value % 100 <= 14:
        return many
    return one if value % 10 == 1 else few if 2 <= value % 10 <= 4 else many


def _decimal(raw: str, places: int = 6) -> Decimal:
    if not re.fullmatch(rf"[+-]?[0-9]{{1,12}}(?:[.,][0-9]{{1,{places}}})?", raw):
        raise UsageError(f"Введи число без пробелов, до {places} знаков после запятой.")
    return Decimal(raw.replace(",", "."))


# Copying a price from a receipt often gives "1 590,00 ₽". Match the entire
# amount, not just the last word, so the thousands cannot become part of a name.
_AMOUNT = r"[+-]?(?:[0-9]{1,3}(?: [0-9]{3}){1,3}|[0-9]{1,12})(?:[.,][0-9]{1,2})?(?: ?₽)?"
_BILL = re.compile(rf"({_AMOUNT}) ([1-9][0-9]{{0,3}})(?: ([+-]?[0-9]{{1,3}}(?:[.,][0-9]{{1,2}})?%?))?")
_EXPENSE = re.compile(rf"(.+?) ({_AMOUNT})")


def _cents(raw: str) -> int:
    if not re.fullmatch(_AMOUNT, raw):
        raise UsageError("Введи сумму до копеек, например 1500,50.")
    amount = _decimal(raw.removesuffix("₽").replace(" ", ""), places=2)
    if amount < 0:
        raise UsageError("Сумма не может быть отрицательной.")
    return int(amount * 100)


def _money(cents: int) -> str:
    return _fmt(Decimal(cents) / 100, money=True)


def _percent(text: str) -> str:
    match = re.fullmatch(r"([+-]?[0-9]{1,12}(?:[.,][0-9]{1,6})?)(?: ?%)? (.+)", " ".join(text.split()))
    if not match:
        raise UsageError("Напиши сначала процент, потом сумму.")
    pct = _decimal(match[1])
    raw = match[2]
    if re.fullmatch(_AMOUNT, raw):
        raw = raw.removesuffix("₽").replace(" ", "")
    base = _decimal(raw)
    if pct < 0:
        raise UsageError("Введи положительный процент. Покажу и скидку, и наценку.")
    share = base * pct / 100
    return (
        f"{_fmt(pct)}% от {_fmt(base)} = <b>{_fmt(share)}</b>\n"
        f"−{_fmt(pct)}% → {_fmt(base - share)}\n"
        f"+{_fmt(pct)}% → {_fmt(base + share)}"
    )


def _split(text: str) -> str:
    bill = _BILL.fullmatch(re.sub(r" %$", "%", " ".join(text.split())))
    if not bill:
        raise UsageError("Укажи сумму и число людей. В конце можно добавить процент чаевых.")
    if re.fullmatch(r"[0-9]{1,3} [1-9][0-9]{2} (?:[1-9][0-9]?|100)", bill[0]) and not re.search(
            r"[\u00a0\u202f]", text):
        # "1 500 4" could also be a bill of 1 for 500 people with 4% tip.
        raise UsageError("Уточни сумму. Напиши её слитно или поставь ₽ после суммы. Для чаевых добавь %.")
    cents, count = _cents(bill[1]), int(bill[2])
    if not cents:
        raise UsageError("Нужна сумма больше нуля.")
    tip = _decimal(bill[3].removesuffix("%"), places=2) if bill[3] else Decimal(0)
    if not 0 <= tip <= 100:
        raise UsageError("Чаевые можно указать от 0 до 100%.")
    cents += int((cents * tip / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    each, extra = divmod(cents, count)
    tip_label = f" · чаевые {_fmt(tip)}%" if tip else ""
    if extra:
        share = (
            f"<b>Делим на {count}</b>{tip_label}\n"
            f"{extra} чел. × {_money(each + 1)}\n{count-extra} чел. × {_money(each)}"
        )
    else:
        share = f"<b>По {_money(each)} с человека</b>\n{count} чел.{tip_label}"
    return f"🧾 {share}\nВсего <b>{_money(cents)}</b>"


def _validate_names(names: list[str]) -> None:
    if any(not name or len(name) > 32 or not any(ch.isalnum() for ch in name) or
           any(unicodedata.category(ch).startswith("C") for ch in name) for name in names):
        raise UsageError("Для каждого участника укажи короткое имя до 32 знаков.")
    keys = {unicodedata.normalize("NFKC", name).casefold() for name in names}
    if len(keys) != len(names):
        raise UsageError("Укажи разные имена. Так будет понятно, кто есть кто.")


def _settlements(paid: list[int]) -> list[tuple[int, int, int]]:
    """Split by integer cents. Charge odd cents to those who paid most first."""
    share, remainder = divmod(sum(paid), len(paid))
    balance = [value - share for value in paid]
    ranked = sorted(range(len(paid)), key=paid.__getitem__, reverse=True)
    for index in ranked[:remainder]:
        balance[index] -= 1
    creditors = [index for index in ranked if balance[index] > 0]
    transfers = []
    for debtor in reversed(ranked):
        while balance[debtor] < 0:
            creditor = creditors[0]
            amount = min(-balance[debtor], balance[creditor])
            transfers.append((debtor, creditor, amount))
            balance[debtor] += amount
            balance[creditor] -= amount
            if not balance[creditor]:
                creditors.pop(0)
    return transfers


def _debts(text: str) -> str:
    entries = re.split(r"[|\n]", text)
    if not 2 <= len(entries) <= 20:
        raise UsageError("Укажи от 2 до 20 участников через | или с новой строки.")
    names, paid = [], []
    for item in entries:
        entry = " ".join(item.split())
        # "=" makes the boundary explicit for participant labels ending in digits.
        if "=" in entry:
            name, _, amount = entry.rpartition("=")
            name, amount = name.strip(), amount.strip()
        elif match := _EXPENSE.fullmatch(entry):
            name, amount = match.groups()
            if re.search(r"(?:^| )[+-]?[0-9]+(?:[.,][0-9]+)?(?: ?₽)?$", name):
                raise UsageError("Проверь сумму. Если имя заканчивается числом, напиши его так — Гость 2 = 300.")
        else:
            raise UsageError("После каждого имени нужна сумма расходов. Можно 0.")
        names.append(name)
        paid.append(_cents(amount))
    _validate_names(names)
    transfers = _settlements(paid)
    total = sum(paid)
    share, rest = divmod(total, len(paid))
    lines = [f"🧾 <b>Общие расходы · {_money(total)}</b>"]
    if rest:
        lines.append(f"{rest} чел. × {_money(share+1)} · {len(paid)-rest} чел. × {_money(share)}")
    else:
        lines.append(f"По {_money(share)} с человека · {len(paid)} чел.")
    if not transfers:
        lines.append("\nВсе в расчёте ✓")
    else:
        lines.append("\n<b>Кто кому переводит</b>")
        for debtor, creditor, amount in transfers:
            lines.append(f"{html.escape(names[debtor])} → {html.escape(names[creditor])} · <b>{_money(amount)}</b>")
    return "\n".join(lines)


# Inputs such as 10^10^10 must fail before a large intermediate is allocated.
_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
    ast.Pow: operator.pow,
}
_UNARY = {
    "sqrt": Decimal.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "log10": Decimal.log10, "abs": abs, "floor": math.floor, "ceil": math.ceil,
}
_CONSTANTS = {"pi": Decimal(str(math.pi)), "e": Decimal(str(math.e))}


def _calculate(node: ast.AST, source: str, depth: int = 0) -> Decimal:
    if depth > 18:
        raise UsageError("Слишком много вложенных действий.")
    def child(item):
        return _calculate(item, source, depth + 1)

    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        literal = ast.get_source_segment(source, node)
        if not literal or len(literal) > 26 or not re.fullmatch(r"[0-9.]+(?:e[+-]?[0-9]{1,3})?", literal):
            raise UsageError("Используй десятичные числа до 26 знаков.")
        result = Decimal(literal)
    elif isinstance(node, ast.Name) and node.id in _CONSTANTS:
        result = _CONSTANTS[node.id]
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        result = child(node.operand)
        if isinstance(node.op, ast.USub):
            result = -result
    elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = child(node.left), child(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 200 or abs(left) > 10**9):
            raise UsageError("Степень ограничена числом 200, основание — 1 миллиардом.")
        if isinstance(node.op, (ast.Div, ast.Mod, ast.FloorDiv)) and not right:
            raise UsageError("На ноль делить нельзя.")
        if isinstance(node.op, (ast.Mod, ast.FloorDiv)):
            # Decimal's // truncates towards zero. Use Python's floor convention.
            q = left // right
            if left % right and (left < 0) != (right < 0):
                q -= 1
            result = q if isinstance(node.op, ast.FloorDiv) else left - q * right
        else:
            result = _BINARY[type(node.op)](left, right)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        func = node.func.id
        if func in _UNARY and len(node.args) == 1:
            result = Decimal(str(_UNARY[func](child(node.args[0]))))
        elif func == "log" and len(node.args) in (1, 2):
            result = Decimal(str(math.log(*(child(item) for item in node.args))))
        elif func == "round" and len(node.args) in (1, 2):
            places = child(node.args[1]) if len(node.args) == 2 else Decimal(0)
            if abs(places) > 12 or places != int(places):
                raise UsageError("Для round выбери целое число знаков от −12 до 12.")
            result = round(child(node.args[0]), int(places))
        else:
            raise UsageError("Проверь название функции и число аргументов.")
    else:
        raise UsageError("Используй только числа, скобки, знаки действий и математические функции.")
    if not result.is_finite() or result and abs(result.adjusted()) > 100:
        raise UsageError("Число за пределами диапазона калькулятора.")
    return result


def _decimal_commas(expr: str) -> str:
    """Treat a comma between digits as a decimal mark except in log/round.

    Those functions accept two arguments. A semicolon at the same nesting
    level disambiguates Russian decimal syntax, as in round(1,235; 2).
    """
    stack = []
    multi_arg = set()
    separators = set()
    commas = {}
    chars = list(expr)
    for i, ch in enumerate(expr):
        if ch == "(":
            stack.append(i)
            if re.search(r"\b(?:round|log)\s*$", expr[:i]):
                multi_arg.add(i)
        elif ch == ")" and stack:
            stack.pop()
        elif ch == ";" and stack and stack[-1] in multi_arg:
            separators.add(stack[-1])
            chars[i] = ","
        elif ch == "," and 0 < i < len(expr) - 1 and expr[i-1].isdigit() and expr[i+1].isdigit():
            commas[i] = stack[-1] if stack else -1
    for i, scope in commas.items():
        if scope not in multi_arg or scope in separators:
            chars[i] = "."
    return "".join(chars)


def safe_calc(expr: str) -> str:
    """Bounded arithmetic. Only recognize the allowed expression nodes above."""
    expr = expr.strip().lower().translate(str.maketrans({"^": "**", "×": "*", "÷": "/", ":": "/", "−": "-", "π": "pi"}))
    if not expr or len(expr) > 120:
        raise UsageError("Напиши выражение до 120 знаков.")
    expr = _decimal_commas(expr)
    if not re.fullmatch(r"[a-z0-9.,()+*/% \t-]+", expr):
        raise UsageError("Проверь знаки в выражении.")
    try:
        tree = ast.parse(expr, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 85:
            raise UsageError("Разбей вычисление на несколько шагов.")
        with localcontext() as ctx:
            ctx.prec = 120
            result = _calculate(tree.body, expr)
            if not result:
                return "0"
            if result == result.to_integral_value():
                return f"{result:.0f}"
            ctx.prec = max(14, result.adjusted() + 14)
            return f"{result.normalize():f}"
    except UsageError:
        raise
    except (ArithmeticError, ValueError, SyntaxError, RecursionError) as exc:
        raise UsageError("Не удалось посчитать. Проверь числа, знаки и скобки.") from exc


# Multipliers to the base unit of each family. Rational factors are applied
# before dividing so common conversions such as 72 km/h -> m/s stay exact.
_UNITS: dict[str, dict[str, tuple[str, str, int, int]]] = {}
_UNIT_FORMS = {
    "мили": ("миля", "мили", "миль"),
    "футы": ("фут", "фута", "футов"),
    "дюймы": ("дюйм", "дюйма", "дюймов"),
    "фунты": ("фунт", "фунта", "фунтов"),
    "соток": ("сотка", "сотки", "соток"),
}
for _family, _group in {
    "length": [
        ("мм mm миллиметр миллиметра миллиметров", 1, 1000), ("см cm сантиметр сантиметра сантиметров", 1, 100),
        ("м m метр метра метров", 1, 1), ("км km километр километра километров", 1000, 1),
        ("мили mi миля миль", 1609344, 1000), ("дюймы in дюйм дюймов дюйма", 254, 10000),
        ("футы ft фут футов фута", 3048, 10000),
    ],
    "area": [
        ("см² см2 cm² cm2", 1, 10000), ("м² м2 m² m2 кв.м", 1, 1),
        ("км² км2 km² km2 кв.км", 10**6, 1), ("га гектар гектара гектаров ha", 10000, 1),
        ("соток сотка сотки", 100, 1), ("ft² ft2", 9290304, 10**8),
    ],
    "volume": [
        ("мл ml миллилитр миллилитра миллилитров см³ см3 cm³ cm3", 1, 1000),
        ("л l литр литра литров", 1, 1), ("м³ м3 m³ m3", 1000, 1),
    ],
    "mass": [
        ("мг mg", 1, 1000000), ("г g гр грамм грамма граммов", 1, 1000),
        ("кг kg килограмм килограмма килограммов", 1, 1),
        ("т t", 1000, 1), ("фунты lb lbs фунт фунта фунтов", 45359237, 100000000),
    ],
    "duration": [
        ("мс ms миллисекунд", 1, 1000), ("с s сек секунд секунды секунда", 1, 1),
        ("мин min минут минуты минута", 60, 1),
        ("ч h час часа часов", 3600, 1), ("дн d день дня дней сутки суток", 86400, 1),
        ("нед неделя недели недель", 604800, 1),
    ],
    "speed": [("м/с m/s", 1, 1), ("км/ч km/h км/час", 5, 18), ("миль/ч mph", 1397, 3125)],
    "bytes": [
        ("Б B байт", 1, 1), ("кБ KB", 1000, 1), ("МБ MB", 10**6, 1), ("ГБ GB", 10**9, 1),
        ("ТБ TB", 10**12, 1), ("КиБ KiB", 1024, 1), ("МиБ MiB", 1024**2, 1),
        ("ГиБ GiB", 1024**3, 1), ("ТиБ TiB", 1024**4, 1),
    ],
    "temp": [("°C C С °С", 1, 1), ("°F F", 1, 1), ("K К", 1, 1)],
}.items():
    for _names, _num, _den in _group:
        for _alias in _names.split():
            _UNITS.setdefault(_alias.casefold(), {})[_family] = (_family, _names.split()[0], _num, _den)


def _quantity(value: Decimal, unit: str) -> str:
    if unit in _UNIT_FORMS:
        unit = _plural(value, *_UNIT_FORMS[unit])
    return f"{_fmt(value)} {unit}"


def _convert(text: str) -> str:
    match = re.fullmatch(
        r"([+-]?[0-9]{1,12}(?:[.,][0-9]{1,6})?)\s*([^\s0-9]\S{0,23})\s+(?:(?:в|to)\s+)?(\S{1,24})",
        text.casefold(),
    )
    if not match:
        raise UsageError("Укажи число, исходную и нужную единицы.")
    value = _decimal(match[1])
    sources, targets = _UNITS.get(match[2]), _UNITS.get(match[3])
    if not sources or not targets:
        raise UsageError("Не знаю такую единицу. Например, поддерживаются км и мили, кг и г, ч и мин, °C и °F.")
    # Cyrillic "с" may mean seconds or Celsius. The other unit decides.
    family = next((key for key in sources if key in targets), None)
    if not family:
        raise UsageError("Выбери единицы одной величины.")
    src, dest = sources[family], targets[family]
    if src[0] == "temp":
        offset = Decimal("273.15")
        celsius = (value - 32) * 5 / 9 if src[1] == "°F" else value - offset if src[1] == "K" else value
        if celsius < -offset:
            raise UsageError("Температура ниже абсолютного нуля.")
        result = celsius * 9 / 5 + 32 if dest[1] == "°F" else celsius + offset if dest[1] == "K" else celsius
    else:
        result = value * src[2] * dest[3] / (src[3] * dest[2])
    rounded = round(result, max(0, 8 - result.adjusted()))
    sign = "=" if rounded == result else "≈"
    return f"{_quantity(value, src[1])} {sign} <b>{_quantity(rounded, dest[1])}</b>"


_MSK = timezone(timedelta(hours=3))
_WEEK = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def _place_key(name: str) -> str:
    return re.sub(r"[\s_\-‐‑–—]+", "", name.casefold().replace("ё", "е"))


# City aliases are explicit. We never accept an arbitrary filesystem or IANA path.
_CITIES = {}
for _zone, _aliases in {
    "Europe/Moscow": "Москва|Москве|мск|Moscow",
    "Europe/Kaliningrad": "Калининград|Калининграде",
    "Europe/Samara": "Самара|Самаре",
    "Asia/Yekaterinburg": "Екатеринбург|Екатеринбурге|екб",
    "Asia/Omsk": "Омск|Омске",
    "Asia/Novosibirsk": "Новосибирск|Новосибирске",
    "Asia/Krasnoyarsk": "Красноярск|Красноярске",
    "Asia/Irkutsk": "Иркутск|Иркутске",
    "Asia/Yakutsk": "Якутск|Якутске",
    "Asia/Vladivostok": "Владивосток|Владивостоке",
    "Asia/Kamchatka": "Камчатка|Камчатке",
    "Europe/Kyiv": "Киев|Киеве|Kyiv|Київ",
    "Europe/Minsk": "Минск|Минске|Minsk",
    "Asia/Almaty": "Алматы|Алма-Ата|Almaty",
    "Asia/Tashkent": "Ташкент|Ташкенте|Tashkent",
    "Asia/Bishkek": "Бишкек|Бишкеке|Bishkek",
    "Asia/Dushanbe": "Душанбе|Dushanbe",
    "Asia/Baku": "Баку|Baku",
    "Asia/Tbilisi": "Тбилиси|Tbilisi",
    "Asia/Yerevan": "Ереван|Ереване|Yerevan",
    "Europe/Istanbul": "Стамбул|Стамбуле|Istanbul",
    "Asia/Dubai": "Дубай|Дубае|Dubai",
    "Europe/London": "Лондон|Лондоне|London",
    "Europe/Paris": "Париж|Париже|Paris",
    "Europe/Berlin": "Берлин|Берлине|Berlin",
    "Europe/Warsaw": "Варшава|Варшаве|Warsaw",
    "Europe/Amsterdam": "Амстердам|Амстердаме|Amsterdam",
    "Europe/Prague": "Прага|Праге|Prague",
    "Europe/Vienna": "Вена|Вене|Vienna",
    "Europe/Helsinki": "Хельсинки|Helsinki",
    "Europe/Riga": "Рига|Риге|Riga",
    "Europe/Vilnius": "Вильнюс|Вильнюсе|Vilnius",
    "Europe/Tallinn": "Таллин|Таллине|Таллинн|Таллинне|Tallinn",
    "Europe/Madrid": "Мадрид|Мадриде|Madrid",
    "Europe/Rome": "Рим|Риме|Rome",
    "America/New_York": "Нью-Йорк|Нью-Йорке|New York|NYC",
    "America/Chicago": "Чикаго|Chicago",
    "America/Toronto": "Торонто|Toronto",
    "America/Los_Angeles": "Лос-Анджелес|Лос-Анджелесе|Los Angeles",
    "America/Vancouver": "Ванкувер|Ванкувере|Vancouver",
    "America/Argentina/Buenos_Aires": "Буэнос-Айрес|Буэнос-Айресе|Buenos Aires",
    "Asia/Tokyo": "Токио|Tokyo",
    "Asia/Seoul": "Сеул|Сеуле|Seoul",
    "Asia/Shanghai": "Пекин|Пекине|Beijing",
    "Asia/Hong_Kong": "Гонконг|Гонконге|Hong Kong",
    "Asia/Bangkok": "Бангкок|Бангкоке|Bangkok",
    "Asia/Singapore": "Сингапур|Сингапуре|Singapore",
    "Australia/Sydney": "Сидней|Сиднее|Sydney",
    "Asia/Kolkata": "Дели|Delhi",
    "Pacific/Auckland": "Окленд|Окленде|Auckland",
}.items():
    for _alias in _aliases.split("|"):
        _CITIES[_place_key(_alias)] = (_zone, _aliases.split("|")[0])
# Several cities share an IANA zone. Keep the requested label on the card.
for _zone, _aliases in (
    ("Europe/Moscow", "Санкт-Петербург|Санкт-Петербурге|Питер|Питере|СПб|Saint Petersburg"),
    ("Europe/Moscow", "Казань|Казани|Kazan"),
    ("Europe/Moscow", "Сочи|Sochi"),
    ("Europe/Moscow", "Краснодар|Краснодаре|Krasnodar"),
    ("Europe/Moscow", "Нижний Новгород|Нижнем Новгороде|Nizhny Novgorod"),
    ("Europe/Moscow", "Ростов-на-Дону|Ростове-на-Дону|Rostov-on-Don"),
    ("Asia/Yekaterinburg", "Уфа|Уфе|Ufa"),
    ("Asia/Yekaterinburg", "Пермь|Перми|Perm"),
    ("Asia/Yekaterinburg", "Челябинск|Челябинске|Chelyabinsk"),
    ("Asia/Almaty", "Астана|Астане|Astana"),
    ("Asia/Shanghai", "Шанхай|Шанхае|Shanghai"),
    ("America/Los_Angeles", "Сан-Франциско|San Francisco"),
    ("Pacific/Auckland", "Веллингтон|Веллингтоне|Wellington"),
    ("Pacific/Auckland", "Новая Зеландия · Окленд|Новая Зеландия|Новой Зеландии|Новую Зеландию|New Zealand"),
):
    for _alias in _aliases.split("|"):
        _CITIES[_place_key(_alias)] = (_zone, _aliases.split("|")[0])


def _resolve_zone(raw: str, *, fuzzy=False):
    raw = re.sub(r"^(?:в|во)\s+", "", raw.strip().casefold())
    if raw in ("gmt", "utc"):
        return UTC, "UTC"
    offset = re.fullmatch(r"(?:(?:utc|gmt)\s*)?([+−-])([0-9]{1,2})(?::?([0-9]{2}))?", raw)
    if offset:
        hour, minute = int(offset[2]), int(offset[3] or "0")
        total = hour * 60 + minute
        if minute >= 60 or total > 14 * 60:
            raise UsageError("Проверь смещение UTC. Допустимы значения от −14 до +14 часов.")
        total = total if offset[1] == "+" else -total
        return timezone(timedelta(minutes=total)), f"UTC{'+' if total >= 0 else '-'}{hour}" + (f":{minute:02}" if minute else "")
    key = _place_key(raw)
    city = _CITIES.get(key)
    if not city and fuzzy and 4 <= len(key) <= 32 and key.isalpha():
        candidates = {_CITIES[item] for item in get_close_matches(key, _CITIES, n=3, cutoff=0.82)}
        if len(candidates) == 1:
            city = candidates.pop()
    if not city:
        raise UsageError("Не узнал город. Вместо него можно указать часовой пояс, например UTC+5:30.")
    try:
        return ZoneInfo(city[0]), city[1]
    except ZoneInfoNotFoundError as exc:
        raise UsageError("Нет данных для этого города. Укажи смещение UTC.") from exc


def local_time(place: str, now: datetime | None = None) -> tuple[datetime, str]:
    tz, name = _resolve_zone(place.strip() or "Москва", fuzzy=True)
    return (now or datetime.now(UTC)).astimezone(tz), name


def _date(raw: str, *, next_after: date | None = None) -> date:
    match = re.fullmatch(r"([0-9]{1,2})[./-]([0-9]{1,2})(?:[./-]([0-9]{4}))?", raw)
    if not match or not match[3] and next_after is None:
        raise UsageError("Напиши дату в формате ДД.ММ.ГГГГ.")
    day, month = int(match[1]), int(match[2])
    if match[3]:
        try:
            return date(int(match[3]), month, day)
        except ValueError:
            raise UsageError("Такой даты в календаре нет.") from None
    # Find the next leap day even across a non-leap century.
    for year in range(next_after.year, min(next_after.year + 9, 10000)):
        try:
            result = date(year, month, day)
        except ValueError:
            continue
        if result >= next_after:
            return result
    raise UsageError("Такой даты в календаре нет.")


def _meeting(text: str, now: datetime) -> str:
    places = [item.strip() for item in text.split("|")]
    if not 2 <= len(places) <= 8:
        raise UsageError("Раздели названия 2–8 городов знаком |.")
    match = re.fullmatch(r"(?:(\S+)\s+)?([0-9]{1,2}):([0-9]{2})\s+(.+)", places[0])
    if not match or int(match[2]) >= 24 or int(match[3]) >= 60:
        raise UsageError("Укажи время в формате ЧЧ:ММ перед первым городом.")
    places[0] = match[4]
    zones = [_resolve_zone(place) for place in places]
    source = zones[0][0]
    day = _date(match[1]) if match[1] else now.astimezone(source).date()
    if not 1901 <= day.year <= 9998:
        raise UsageError("Выбери год с 1901 по 9998.")
    # Test both folds by round-tripping through UTC. A DST switch can
    # produce no occurrence of a local time, or two distinct occurrences.
    wall = datetime(day.year, day.month, day.day, int(match[2]), int(match[3]))
    instants = {wall.replace(tzinfo=source, fold=fold).astimezone(UTC) for fold in (0, 1)}
    instants = {instant for instant in instants if instant.astimezone(source).replace(tzinfo=None) == wall}
    if not instants:
        raise UsageError("В первом городе такого времени нет из-за перевода часов. Выбери другое.")
    if len(instants) > 1:
        raise UsageError("Из-за перевода часов это время встречается дважды. Для первого города укажи смещение UTC.")
    instant = instants.pop()
    lines = ["🌍 <b>Одна встреча · местное время</b>"]
    for zone, label in zones:
        local = instant.astimezone(zone)
        suffix = ""
        if isinstance(zone, ZoneInfo):
            # The same local hour can occur twice during a DST rollback.
            seconds = int(local.utcoffset().total_seconds())
            hours, remaining = divmod(abs(seconds), 3600)
            minutes, seconds_part = divmod(remaining, 60)
            suffix = f" · UTC{'+' if seconds >= 0 else '-'}{hours}"
            if minutes or seconds_part:
                suffix += f":{minutes:02d}"
            if seconds_part:
                suffix += f":{seconds_part:02d}"
        lines.append(f"<b>{local:%H:%M}</b> · {label} · {_WEEK[local.weekday()]}, {local:%d.%m.%Y}{suffix}")
    return "\n".join(lines)


def _focus(text: str) -> str:
    match = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})\s+([0-9]{1,2})\s*[xх×*]\s*([0-9]{1,3})(?:\s+([0-9]{1,2}))?", text.casefold())
    if not match:
        raise UsageError("Укажи время старта, число раундов и минуты. По умолчанию пауза длится 5 минут.")
    hour, minute, rounds, work = map(int, match.group(1, 2, 3, 4))
    pause = int(match[5] or "5")
    if hour > 23 or minute > 59 or not 1 <= rounds <= 12 or not 1 <= work <= 180 or pause > 60:
        raise UsageError("Проверь время. Можно 1–12 раундов по 1–180 минут, перерыв до часа.")
    start = hour * 60 + minute
    breaks = f" · паузы по {pause} мин" if rounds > 1 and pause else ""
    lines = [f"⏱ <b>{rounds * work} мин работы</b>{breaks}"]
    def clock(minutes: int) -> str:
        day, local = divmod(minutes, 1440)
        return f"{local//60:02}:{local%60:02}" + (f" (+{day} дн.)" if day else "")

    for index in range(rounds):
        lines.append(f"{index+1}. <b>{clock(start)} – {clock(start+work)}</b>")
        start += work + pause
    lines.append("<i>Это план без уведомлений.</i>")
    return "\n".join(lines)


def _days(text: str, today: date) -> str:
    items = text.split()
    if len(items) not in (1, 2):
        raise UsageError("Укажи одну дату или две через пробел.")
    start = _date(items[0], next_after=today) if len(items) == 2 else today
    end = _date(items[-1], next_after=start)
    span = (end - start).days
    if len(items) == 2:
        return f"📅 <b>{abs(span)} дн.</b> между {start:%d.%m.%Y} и {end:%d.%m.%Y}"
    if span == 0:
        return f"📅 <b>Сегодня</b> · {today:%d.%m.%Y}"
    return (f"📅 До {end:%d.%m.%Y} осталось <b>{span} дн.</b>" if span > 0
            else f"📅 С {end:%d.%m.%Y} прошло <b>{-span} дн.</b>")


def _age(text: str, today: date) -> str:
    born = _date(text)
    if born > today:
        raise UsageError("Эта дата ещё не наступила.")
    def anniversary(year: int) -> date:
        try:
            return born.replace(year=year)
        except ValueError:
            return born.replace(year=year, day=28)

    birthday = anniversary(today.year)
    years = today.year - born.year - (today < birthday)
    if birthday < today:
        birthday = anniversary(today.year + 1)
    next_day = (birthday - today).days
    label = _plural(years, "год", "года", "лет")
    detail = "Сегодня день рождения 🎉" if not next_day else f"До дня рождения {next_day} дн."
    return f"<b>{years} {label}</b> · {(today-born).days} дн. жизни\n{detail}"


def _year(now: datetime) -> str:
    elapsed = now - now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    remaining = now.replace(year=now.year+1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0) - now
    fraction = elapsed / (elapsed + remaining)
    count = int(16 * fraction)
    if remaining.days:
        countdown = f"{remaining.days} дн. {remaining.seconds//3600} ч."
    else:
        hours, seconds = divmod(math.ceil(remaining.total_seconds()), 3600)
        minutes, seconds = divmod(seconds, 60)
        countdown = f"{hours} ч. {minutes} мин." if hours else f"{minutes} мин. {seconds} сек."
    percent = f"{math.floor(fraction*1000)/10:.1f}".replace(".", ",")
    return (f"<b>{now.year}</b>  {'▰'*count}{'▱'*(16-count)}  <b>{percent}%</b>\n"
            f"До Нового года {countdown} · МСК")


_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
          (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def _roman_value(number: int) -> str:
    parts = []
    for value, symbol in _ROMAN:
        times, number = divmod(number, value)
        parts.append(symbol * times)
    return "".join(parts)


def _roman(text: str) -> str:
    if re.fullmatch(r"[0-9]{1,4}", text):
        n = int(text)
        if n > 0 and n <= 3999:
            return f"{n} = <b>{_roman_value(n)}</b>"
    raw = text.upper()
    if re.fullmatch(r"[IVXLCDM]{1,15}", raw):
        values = {symbol: value for value, symbol in _ROMAN}
        n = sum(-values[ch] if values[ch] < values.get(raw[i+1:i+2], 0) else values[ch] for i, ch in enumerate(raw))
        if 1 <= n <= 3999 and _roman_value(n) == raw:
            return f"{raw} = <b>{n}</b>"
    raise UsageError("Укажи число от 1 до 3999 или римскую запись.")


_MORSE: dict[str, str] = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    "А": ".-", "Б": "-...", "В": ".--", "Г": "--.", "Д": "-..", "Е": ".", "Ж": "...-", "З": "--..",
    "И": "..", "Й": ".---", "К": "-.-", "Л": ".-..", "М": "--", "Н": "-.", "О": "---", "П": ".--.",
    "Р": ".-.", "С": "...", "Т": "-", "У": "..-", "Ф": "..-.", "Х": "....", "Ц": "-.-.", "Ч": "---.",
    "Ш": "----", "Щ": "--.-", "Ъ": "--.--", "Ы": "-.--", "Ь": "-..-", "Э": "..-..", "Ю": "..--", "Я": ".-.-",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "!": "-.-.--",
}
_KAO: dict[str, str] = {
    "shrug": "¯\\_(ツ)_/¯", "flip": "(╯°□°）╯︵ ┻━┻", "unflip": "┬─┬ ノ( ゜-゜ノ)",
    "lenny": "( ͡° ͜ʖ ͡°)", "hug": "(づ｡◕‿‿◕｡)づ", "cry": "(╥﹏╥)",
    "happy": "(｡◕‿◕｡)", "bear": "ʕ•ᴥ•ʔ", "love": "(♡´▽`♡)", "wow": "(⊙_⊙)",
}


_EN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,./~QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?"
_RU = "ёйцукенгшщзхъфывапролджэячсмитьбю.ЁЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,"
_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                 ("a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n",
                  "o", "p", "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "",
                  "e", "yu", "ya"), strict=True))
_TO_RU, _TO_EN = str.maketrans(_EN, _RU), str.maketrans(_RU, _EN)


def _layout(text: str) -> str:
    """Switch the keyboard in each word, preserving mixed-language spacing."""
    def fix(match):
        token = match.group()
        if "@" in token or token.lower().startswith(("http://", "https://", "www.", "t.me/", "#")):
            return token
        ru = len(re.findall(r"[А-Яа-яЁё]", token))
        en = len(re.findall(r"[a-zA-Z]", token))
        if ru == en:
            return token
        return token.translate(_TO_RU if en > ru else _TO_EN)

    return html.escape(re.sub(r"\S+", fix, text))


def _translit(text: str) -> str:
    def convert(match):
        word = match.group()
        uppercase = len(word) > 1 and word.isupper()
        return "".join(_LATIN[ch.lower()].upper() if uppercase else
                       _LATIN[ch.lower()].capitalize() if ch.isupper() else _LATIN[ch] for ch in word)

    return html.escape(re.sub(r"[А-Яа-яЁё]+", convert, text))


def _clean(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if line or lines and lines[-1]:
            lines.append(re.sub(r" +([,.;:!?…])", r"\1", line))
    return html.escape("\n".join(lines).strip())


def _checklist(text: str) -> str:
    seen, lines = set(), []
    # Pipes are explicit separators. This keeps decimal commas intact.
    for item in re.split(r"[|\n]" if "|" in text else r"\n|(?<![0-9]),|,(?![0-9])", text):
        item = re.sub(r"^(?:[•▪◦□☐-]|[0-9]+[.)])\s+", "", " ".join(item.split()))
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            lines.append("▫️ " + html.escape(item))
    if not 1 <= len(lines) <= 40:
        raise UsageError("Добавь от 1 до 40 пунктов списка.")
    return f"📋 <b>Список · {len(lines)}</b>\n" + "\n".join(lines)


def _words(text: str) -> str:
    total = len(re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", text))
    characters = len(re.sub(r"\s+", "", text))
    lines = sum(bool(line.strip()) for line in text.splitlines())
    reading = max(1, math.ceil(total * 60 / 200))
    time_label = f"{reading} сек." if reading < 60 else f"{math.ceil(reading/60)} мин."
    return (f"<b>Слов · {total}</b>    Строк · {lines}\n"
            f"Знаков · {len(text)}    Без пробелов · {characters}\n"
            f"На чтение ≈ {time_label}")


def _binary(text: str) -> str:
    bits = "".join(text.split())
    if bits and set(bits) <= {"1", "0"} and len(bits) % 8 == 0:
        try:
            decoded = bytes(int(bits[i:i+8], 2) for i in range(0, len(bits), 8)).decode()
        except UnicodeDecodeError as exc:
            raise UsageError("Байты не образуют текст UTF-8.") from exc
        if any(not ch.isprintable() and ch not in "\n\t\u200c\u200d" for ch in decoded) or not valid_user_text(decoded):
            raise UsageError("В байтах есть непечатные символы.")
        return f"<code>{html.escape(decoded)}</code>"
    encoded = text.encode("utf-8")
    if len(encoded) > 432:  # 9n-1 characters for the groups, 13 for the tags.
        raise UsageError("В двоичной записи получится слишком длинный ответ. Выбери короткую фразу.")
    return "<code>" + " ".join(f"{b:08b}" for b in encoded) + "</code>"


def _alternating(text: str) -> str:
    result, high = [], False
    for ch in text:
        result.append(ch.upper() if high else ch.lower())
        if ch.isalpha():
            high = not high
    return html.escape("".join(result))


def _morse(text: str) -> str:
    words = [" ".join(_MORSE.get(ch, "?") for ch in word) for word in text.upper().replace("Ё", "Е").split()]
    return "<code>" + " / ".join(words) + "</code>"


def _options(text: str) -> list[str]:
    if "|" in text or "\n" in text:
        items = re.split(r"[|\n]", text)
    elif re.search(r"\sили\s", text, re.IGNORECASE):
        items = re.split(r"(?<![0-9]),|,(?![0-9])|\sили\s", text, flags=re.IGNORECASE)
    else:
        items = text.split(",")
    return [" ".join(item.split()) for item in items if item.strip()]


def _teams(text: str, reply: str, rng) -> str:
    parts = text.split(maxsplit=1)
    if not parts or not re.fullmatch(r"[0-9]{1,2}", parts[0]):
        raise UsageError("Сначала укажи число команд, потом перечисли участников через |.")
    n = int(parts[0])
    members = _options(parts[1] if len(parts) == 2 else reply)
    if not 2 <= n <= 12 or not n <= len(members) <= 48:
        raise UsageError("Разделю до 48 человек на 2–12 команд. Участников должно хватить на все команды.")
    _validate_names(members)
    rng.shuffle(members)
    lines = ["🏆 <b>Составы на игру</b>"]
    for index in range(n):
        names = ", ".join(html.escape(name) for name in members[index::n])
        lines.append(f"<b>{index+1}.</b> {names}")
    return "\n".join(lines)


def _pick(text: str, rng) -> str:
    options = _options(text)
    if not 2 <= len(options) <= 48 or max(map(len, options)) > 200:
        raise UsageError("Дай от 2 до 48 вариантов, до 200 знаков каждый.")
    return f"🎯 Выбираю <b>{html.escape(rng.choice(options))}</b>"


def _roll(text: str, rng) -> str:
    match = re.fullmatch(r"([0-9]{1,2})?[dдк]([0-9]{1,3})\s*([+-]\s*[0-9]{1,4})?", text.casefold() or "1d6")
    if not match or int(match[1] or 1) < 1 or int(match[2]) < 2:
        raise UsageError("Брось до 99 кубиков. На каждом от 2 до 999 граней.")
    count, sides = int(match[1] or 1), int(match[2])
    bonus = int("".join((match[3] or "0").split()))
    rolls = [rng.randint(1, sides) for _ in range(count)]
    extra = f" {bonus:+d}" if bonus else ""
    return f"🎲 <b>{sum(rolls)+bonus}</b> · {count}d{sides}{extra}\n" + " + ".join(map(str, rolls)) + extra


def _rand(text: str, rng) -> str:
    parts = text.split()
    if len(parts) > 2 or not all(re.fullmatch(r"[+-]?[0-9]{1,12}", part) for part in parts):
        raise UsageError("Выбери одну или две целые границы, до 12 цифр каждая.")
    low, high = sorted(map(int, parts if len(parts) == 2 else ["1", text or "100"]))
    return f"🎲 <b>{rng.randint(low, high)}</b> · число от {low} до {high}"


_QUIZZES = {
    "эмодзи": (
        ("🐟 🚫 🐟 🦀 = 🐟", "На безрыбье и рак рыба."),
        ("7️⃣ 📏 1️⃣ ✂️", "Семь раз отмерь, один раз отрежь."),
        ("🐺 😱 🌲 🚫", "Волков бояться — в лес не ходить."),
        ("🛷 ☀️ 🛒 ❄️", "Готовь сани летом, а телегу зимой."),
        ("🐦 ✋ 👍 🐦 ☁️", "Лучше синица в руках, чем журавль в небе."),
        ("🍎 🌳 📏 👣", "Яблоко от яблони недалеко падает."),
        ("👁️ 😱 👐 ⚒️", "Глаза боятся, а руки делают."),
        ("🌅 ⏰ 🐦 🪱", "Кто рано встаёт, тому Бог подаёт. Или ранняя птичка червячка ловит!"),
    ),
    "мир": (
        ("Где южнее — в Риме или Нью-Йорке?", "В Нью-Йорке, около 40,7° с. ш. Рим расположен на 41,9° с. ш."),
        ("В какой части света есть и Северное, и Южное, и Восточное, и Западное полушария?", "Африка. Её пересекают и экватор, и нулевой меридиан."),
        ("Какое море лишено берегов?", "Саргассово. Его границы образуют океанические течения."),
        ("Какой город стоит на двух континентах по обе стороны Босфора?", "Стамбул. По разные стороны пролива — Европа и Азия."),
        ("Какое самое глубокое озеро на Земле?", "Байкал. Максимальная глубина — 1642 м."),
        ("У какой планеты самые короткие сутки?", "Юпитер делает оборот вокруг оси примерно за 10 часов."),
        ("Где находится самая большая пустыня Земли?", "В Антарктиде. Пустыню определяют по количеству осадков."),
        ("В какой стране находится город, по названию которого получила имя джинсовая ткань деним?", "Во Франции. De Nîmes означает «из Нима»."),
    ),
    "логика": (
        ("Ты обогнал бегуна, который шёл вторым. Какое место теперь у тебя?", "Второе. Ты занял его место."),
        ("Сколько месяцев в году содержат 28 дней?", "Все 12. В каждом есть 28-е число."),
        ("Два отца и два сына съели по яблоку. Как им хватило трёх яблок?", "Это дедушка, его сын и внук."),
        ("Часы бьют шесть раз за пять секунд. За сколько они пробьют двенадцать?", "За 11 секунд. Между двенадцатью ударами одиннадцать пауз."),
        ("Пруд зарастает вдвое каждый день. На 30-й день он зарос весь. Когда заросла половина?", "На 29-й день, ровно за одно удвоение до конца."),
        ("Сколько раз за сутки минутная и часовая стрелки совпадают?", "22 раза. За 12 часов минутная обгоняет часовую 11 раз."),
        ("Что тяжелее — килограмм ваты или килограмм железа?", "Масса одинакова. И там и там килограмм."),
        ("У тебя пять свечей. Две задули, три полностью сгорели. Сколько свечей осталось?", "Две, те самые погашенные свечи."),
    ),
}


def _quiz(text: str, rng) -> str:
    topic = text.casefold() if text else rng.choice(tuple(_QUIZZES))
    if topic not in _QUIZZES:
        raise UsageError("Выбери тему «эмодзи», «логика» или «мир».")
    q, a = rng.choice(_QUIZZES[topic])
    title = "Угадай пословицу" if topic == "эмодзи" else "Вопрос на логику" if topic == "логика" else "Вокруг света"
    return f"🎯 <b>{title}</b>\n{q}\n\nОтвет под спойлером ↓\n<tg-spoiler>{a}</tg-spoiler>"


def _story(text: str, rng) -> str:
    if len(text) > 60:
        raise UsageError("Придумай имя до 60 знаков.")
    hero = html.escape(text) if text else rng.choice(("Кот Барсик", "Хомяк Антон", "Дарув", "Капитан Пельмень"))
    location = rng.choice(("В пустой электричке", "На последнем этаже библиотеки", "В очереди за шаурмой",
                           "В гостиной на Луне", "В заброшенном аквапарке", "В полночь у холодильника"))
    scene = rng.choice(("вдруг зазвонил телефон из будущего", "открылась дверь в понедельник",
                        "кто-то нажал кнопку «Отменить зиму»", "из тумана выехал трамвай с табличкой «Домой»",
                        "появился чемодан с надписью «Вернуть вчера»", "погас свет, а потом включилась гравитация"))
    return (f"🎬 <b>История по кругу</b>\nВ главной роли — <b>{hero}</b>.\n\n{location} {scene}.\n\n"
            "<i>Продолжи одной фразой и передай ход.</i>")


def _excuse(rng) -> str:
    culprit = rng.choice(("кот", "будильник", "автобус", "чайник", "робот-пылесос", "голубь у подъезда"))
    issue = rng.choice(("потребовал переговоров", "решил стать блогером", "объявил пятницу выходным",
                        "попросил обновить прошивку", "переехал в другой часовой пояс", "напомнил про незакрытый квест"))
    ending = rng.choice(("Спорить было бесполезно.", "Составляем протокол.", "Теперь я его менеджер.",
                         "Без свидетелей не разойтись.", "Это уже вторая серия.", "Прошу понять и принести пиццу."))
    return f"😅 Причина опоздания уважительная — {culprit} {issue}. {ending}"


_TRUTHS = (
    "Какой суперспособностью ты пользовался бы только по понедельникам?",
    "За какую свою странную привычку ты бы выдал себе медаль?",
    "На что бы ты потратил лишний час в сутках?",
    "Какое блюдо ты готов есть неделю подряд?",
    "У какой вещи в твоей комнате самая смешная история?",
    "Какой день за последний месяц хочется повторить?",
    "Какой комплимент ты помнишь до сих пор?",
    "Как назывался бы фильм про твоё утро?",
)
_DARES = (
    "Опиши этот день тремя эмодзи. Остальные попробуют расшифровать.",
    "Представь, что твой чайник стал мэром. Напиши его первое обещание.",
    "Придумай рекламу носка, который остался без пары.",
    "Назови три причины, по которым пиццу стоит считать салатом.",
    "Ответь на следующее сообщение в духе спортивного комментатора.",
    "Придумай прогноз погоды для своего настроения.",
    "Придумай название рок-группы из содержимого холодильника.",
    "Поблагодари будильник в одном четверостишии.",
)
_COMPLIMENTS = (
    "От твоих сообщений хочется улыбаться прямо в экран 💗",
    "У тебя талант превращать «ну привет» в три часа классного разговора.",
    "Ты тот человек, с которым даже в очереди было бы весело.",
    "С тобой можно отправить странный мем без трёх абзацев объяснений. Ценю!",
    "Твои голосовые — единственный подкаст, который я не ускоряю.",
    "Рядом с тобой обычные дни запоминаются ✨",
    "Мне нравится, что с тобой можно и смеяться, и спокойно молчать.",
)
_WISHES = (
    "Скоро найдётся вещь, для которой ты уже купил замену.",
    "Сегодня загаданное сбудется. На всякий случай загадай чай.",
    "Скоро ты услышишь три заветных слова «Я уже выхожу».",
    "День идеально подходит, чтобы наконец назвать файл по-человечески.",
    "Кто-то готовит тебе сюрприз. Возможно, это курьер.",
    "Случайное «а пойдём?» превратится в отличный вечер.",
    "Сегодня у тебя получится закрыть ещё одну вкладку. Верю.",
    "Ближайший хороший знак — зелёный на твоём переходе.",
)


def _tod(text: str, rng) -> str:
    mode = text.casefold() if text else rng.choice(("правда", "действие"))
    if mode in ("правда", "truth"):
        return f"💬 <b>Правда</b>\n{rng.choice(_TRUTHS)}"
    if mode in ("действие", "dare"):
        return f"🎭 <b>Действие</b>\n{rng.choice(_DARES)}"
    raise UsageError("Выбери «правда» или «действие». Без аргумента решит случай.")


def _match(text: str) -> str:
    pair = _options(text)
    if len(pair) != 2 or any(len(label) > 60 for label in pair):
        raise UsageError("Раздели два имени знаком |. Каждое до 60 знаков.")
    # Stable joke score. Order and capitalization do not matter.
    key = "|".join(sorted(label.casefold() for label in pair))
    pct = random.Random(key).randint(0, 100)
    detail = ("Искры есть, но это статическое электричество." if pct < 25 else "Нужен совместный перекус." if pct < 60
              else "Уже можно делить плейлист." if pct < 90 else "Совпали даже пароли от Wi-Fi.")
    return f"💞 {html.escape(pair[0])} + {html.escape(pair[1])} · <b>{pct}%</b>\n{detail}\n<i>Шуточный прогноз</i>"


def _rate(text: str, rng) -> str:
    if not text or len(text) > 100:
        raise UsageError("Напиши, что оценить, до 100 знаков.")
    score = rng.randint(0, 10)
    comment = ("Смело. Даже для меня." if score <= 3 else "Добавим сыр — и можно обсуждать." if score < 7
               else "Респект от жюри на диване." if score < 10 else "Овации стоя!")
    return f"🏆 <b>{html.escape(text)}</b>\n{'★'*score}{'☆'*(10-score)} · {score}/10\n<i>{comment}</i>"


def _kao(text: str, rng) -> str:
    if not text:
        return rng.choice(tuple(_KAO.values()))
    if text.casefold() not in _KAO:
        raise UsageError("Доступные эмоции — " + ", ".join(_KAO) + ".")
    return _KAO[text.casefold()]


_TEXT_TOOLS = {
    "layout": _layout, "clean": _clean, "translit": _translit, "words": _words,
    "list": _checklist, "bin": _binary, "morse": _morse, "mock": _alternating,
    "clap": lambda text: "👏 " + " 👏 ".join(html.escape(text).split()) + " 👏",
    "spoiler": lambda text: f"<tg-spoiler>{html.escape(text)}</tg-spoiler>",
    "quote": lambda text: f"<blockquote>{html.escape(text)}</blockquote>",
}
_TOOLS = {
    "calc": lambda text: f"= <b>{safe_calc(text)}</b>", "pct": _percent, "split": _split, "debt": _debts,
    "focus": _focus, "convert": _convert, "rom": _roman, "match": _match,
}
_FUN = {
    "pick": _pick, "roll": _roll, "rand": _rand, "quiz": _quiz, "story": _story, "tod": _tod,
    "kao": _kao, "rate": _rate,
}
_RNG = random.SystemRandom()


def render(name: str, arg: str = "", *, reply: str = "", now: datetime | None = None, rng=None) -> str:
    """Return one Telegram HTML message, or raise UsageError for a private hint."""
    rng = rng or _RNG
    now = (now or datetime.now(UTC)).astimezone(_MSK)
    arg, reply = arg.strip(), reply.strip()
    if max(len(arg), len(reply)) > 4096:
        raise UsageError("Выбери текст до 4096 знаков.")
    source = arg or (reply if name in _TEXT_TOOLS else "")
    if source and not valid_user_text(source):
        raise UsageError("В тексте есть непечатные знаки. Введи текст ещё раз.")
    with localcontext() as ctx:
        ctx.prec = 60
        if name in _TEXT_TOOLS:
            if not source:
                raise UsageError("Добавь текст после команды или ответь на сообщение с текстом.")
            if name == "quote" and len(source) > 280:
                raise UsageError("Для цитаты выбери фразу до 280 знаков.")
            value = _TEXT_TOOLS[name](source)
        elif name in _TOOLS:
            value = _TOOLS[name](arg)
        elif name in _FUN:
            value = _FUN[name](arg, rng)
        elif name == "teams":
            value = _teams(arg, reply, rng)
        elif name == "meet":
            value = _meeting(arg, now)
        elif name == "age":
            value = _age(arg, now.date())
        elif name == "days":
            value = _days(arg, now.date())
        elif name == "year":
            value = _year(now)
        elif name == "hug":
            if len(arg) > 100:
                raise UsageError("Для объятий нужна короткая подпись, до 100 знаков.")
            value = "ʕっ•ᴥ•ʔっ  <b>" + html.escape(arg or "Обнимаю!") + "</b>"
        elif name == "compliment":
            value = rng.choice(_COMPLIMENTS)
        elif name == "wish":
            value = f"🥠 <b>Твоё предсказание</b>\n{rng.choice(_WISHES)}"
        elif name == "excuse":
            value = _excuse(rng)
        else:
            raise KeyError(name)
    # Leave room for the Business watermark, including surrogate pairs.
    if not value.strip():
        raise UsageError("После обработки ничего не осталось. Попробуй другой текст.")
    if len(value.encode("utf-16-le")) > 7800:
        raise UsageError("Ответ не помещается в сообщение Telegram. Попробуй более короткий текст.")
    return value


@lru_cache(maxsize=1)
def _quote_font_data() -> bytes:
    """The same local Manrope file works in source and portable builds."""
    try:
        path = Path(__file__).with_name("web") / "manrope.woff2"
        return __spec__.loader.get_data(str(path))
    except (OSError, AttributeError):
        return b""


def _quote_lines(text: str, font, width: int) -> list[str]:
    lines = []
    short_words = {"в", "к", "и", "у", "с", "от", "до", "на", "по", "за", "но", "не", "из", "со", "во"}
    for paragraph in text.strip().splitlines():
        start = len(lines)
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if not line or font.getlength(candidate) <= width:
                line = candidate
                continue
            prefix, _, end = line.rpartition(" ")
            if (prefix and (word in ("—", "–") or end.casefold() in short_words)
                    and font.getlength(f"{end} {word}") <= width):
                line, word = prefix, f"{end} {word}"
            lines.append(line)
            line = word
        # Keep a short last word with its neighbour whenever the line fits.
        if len(lines) > start and line and " " not in line:
            prefix, _, last = lines[-1].rpartition(" ")
            if prefix and last not in ("—", "–") and font.getlength(f"{last} {line}") <= width:
                lines[-1], line = prefix, f"{last} {line}"
        lines.append(line)
    return lines


def quote_card(text: str, logo_data: str, author: str = "") -> bytes | None:
    """Render a shareable quote locally, falling back to Telegram for unsupported text."""
    if not 0 < len(text) <= 280 or not valid_user_text(text):
        return None
    if author and (len(author) > 64 or len(author.splitlines()) != 1 or not valid_user_text(author)):
        return None
    if any(ord(ch) > 0x23FF or 0x300 <= ord(ch) <= 0x36F for ch in text + author):
        return None
    from base64 import b64decode
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

    # Avoid missing-glyph boxes when the subset or host font lacks a script.
    uncommon = {ch for ch in text + author if not ch.isspace()
                and not (" " <= ch <= "~" or "А" <= ch <= "я" or ch in "ёЁ")}

    def supports(font):
        if not uncommon:
            return True
        missing = font.getmask("\uffff")
        for ch in uncommon:
            mask = font.getmask(ch)
            if not mask.getbbox() or (mask.size == missing.size and bytes(mask) == bytes(missing)):
                return False
        return True

    def get_font(size):
        data = _quote_font_data()
        if data:
            try:
                face = ImageFont.truetype(BytesIO(data), size)
                face.set_variation_by_name("ExtraBold")
                if supports(face):
                    return face
            except (OSError, ValueError, AttributeError):
                # Some builds of FreeType ship without WOFF2 or variations.
                pass
        for family in (
            "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "Roboto-Bold.ttf",
            "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf", "Roboto-Regular.ttf"
        ):
            try:
                face = ImageFont.truetype(family, size)
                if supports(face):
                    return face
            except OSError:
                continue
        return None

    width, left, available = 1080, 94, 892
    sizes = (80, 72, 64, 58, 52, 46, 40, 36)
    start = 0 if len(text) <= 24 else 2 if len(text) <= 60 else 3
    for size in sizes[start:]:
        font = get_font(size)
        if font is None:
            return None
        lines = _quote_lines(text, font, available)
        if len(lines) * size <= 540 and all(font.getlength(line) <= available for line in lines):
            break
    else:
        return None
    small = get_font(33)
    if not small or author and small.getlength(author) > 520:
        return None

    step = round(size * 1.32)
    height = max(510, 332 + step * len(lines))
    image = Image.new("RGB", (width, height), "#fff2f6")
    glow = ImageOps.invert(Image.radial_gradient("L")).point(
        lambda v: max(0, v-83)*255/172
    ).resize((1180, 1040))
    image.paste("#ff88b5", (400, -610, 1580, 430), glow)
    image.paste("#ffb6d2", (-530, height-430, 650, height+610), glow)
    shadow = Image.new("L", image.size, 0)
    ImageDraw.Draw(shadow).rounded_rectangle((38, 44, width-38, height-24), 54, fill=30)
    image.paste("#a13f69", (0, 0), shadow.filter(ImageFilter.GaussianBlur(14)))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle((34, 34, width-34, height-34), 54, fill=(255, 255, 255, 195),
                           outline=(255, 255, 255, 245), width=3)
    # Smooth the decorative marks separately from the text and avatar.
    marks = Image.new("L", (400, 300))
    mark_pen = ImageDraw.Draw(marks)
    for x in (8, 208):
        mark_pen.arc((x, 8, x+312, 312), start=180, end=262, fill=255, width=44)
        mark_pen.rounded_rectangle((x, 136, x+144, 276), 44, fill=255)
    image.paste("#eb3179", (left-2, 66, left+98, 141), marks.resize((100, 75), Image.Resampling.LANCZOS))
    top = font.getbbox(lines[0])[1]
    bottom = font.getbbox(lines[-1])[3] + (len(lines)-1) * step
    y = (135 + height - 159 - top - bottom) // 2
    for line in lines:
        draw.text((left, y), line, font=font, fill="#251c25")
        y += step
    draw.line((left, height-159, width-left, height-159), fill=(94, 38, 68, 30), width=2)
    icon = Image.open(BytesIO(b64decode(logo_data.split(",", 1)[1]))).convert("RGBA")
    mask = Image.new("L", icon.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, icon.width-1, icon.height-1), fill=255)
    icon.putalpha(mask)
    icon.thumbnail((78, 78), Image.Resampling.LANCZOS)
    image.paste(icon, (left, height-133), icon)
    draw.text((left+96, height-96), "Daruv", font=small, fill="#251c25", anchor="lm")
    if author:
        draw.text((width-left, height-96), author, font=small, fill="#705a65", anchor="rm")
    else:
        for x, y, size in ((width-left-17, height-101, 17), (width-left-42, height-78, 8)):
            short = size // 3
            draw.polygon(((x, y-size), (x+short, y-short), (x+size, y), (x+short, y+short),
                          (x, y+size), (x-short, y+short), (x-size, y), (x-short, y-short)), fill="#eb3179")
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
