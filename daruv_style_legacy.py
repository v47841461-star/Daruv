"""Previous phrase-rewrite mode, retained for offline compatibility checks."""
import re

from daruv_preferences import STYLES
from daruv_corpus_reader import lookup as lookup_full_corpus
from daruv_style_lexicon import PHRASES, STYLE_KEYS
from daruv_style_bank import stylize_productive
from daruv_style_context import stylize_context
from daruv_style_slang import END as SLANG_BOUNDARY, RAW_STYLE, slang_clause

PROTECTED = re.compile(
    r'(https?://[^\s]+|tg://[^\s]+|(?:www\.|t\.me/)[^\s]+|'
    r'[\w.+-]+@[\w.-]+\.[\w-]+|(?:[\w-]+\.)+[a-zа-я]{2,}(?:/[^\s]*)?|'
    r'[@#][\w]+|`[^`]*`|«[^»]*»|“[^”]*”|"[^"]*"|<[^<>]*>)',
    re.IGNORECASE,
)
CRITICAL = re.compile(
    r"\b(?:sos|срочно|пожар\w*|горит|помогите|скорая|полиция|авари\w*|"
    r"умира\w*|умер\w*|смерт\w*|погиб\w*|больниц\w*|суицид\w*|"
    r"не могу дышать|навредить себе|мне плохо)\b", re.IGNORECASE,
)

def _key(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def _load_phrases():
    result = {}
    standalone = set()
    for line in PHRASES.strip().splitlines():
        origins, *variants = line.strip().split("|")
        if len(variants) != len(STYLE_KEYS) or not all(variants):
            raise ValueError(f"Bad style dictionary row: {origins}")
        whole = origins.startswith("!")
        for alias in origins.lstrip("!").split("/"):
            name = _key(alias)
            entry = tuple(variants)
            if name in result and result[name] != entry:
                raise ValueError(f"Conflicting style aliases: {name}")
            result[name] = entry
            if whole:
                standalone.add(name)
    return result, standalone


LEXICON, STANDALONE = _load_phrases()
STYLE_COLUMN = dict(zip(STYLE_KEYS, range(len(STYLE_KEYS))))
CLAUSE_WORD = re.compile(r"^[^\w]*$", re.UNICODE)
CLAUSE_BREAK = re.compile(r"[.!?…\n][ \t]*$")
PHRASE_MATCH = re.compile(
    r"(?<![\w-])(?:" + "|".join(
        re.escape(alias).replace(r"\ ", r"[ \t]+").replace("е", "[её]")
        for alias in sorted(LEXICON, key=lambda a: (len(a), a), reverse=True)
    ) + r")(?![\w-])",
    re.IGNORECASE,
)


def _with_case(original, alternate):
    if original.isupper():
        return alternate.upper()
    if original and original[0].islower():
        return alternate[:1].lower() + alternate[1:]
    return alternate


def stylize(raw, key):
    text = raw.strip()
    if not text or key not in STYLES or key == "natural" or text.startswith((".", "/", "!")) or CRITICAL.search(text):
        return raw
    pieces = PROTECTED.split(text)
    if len(pieces) == 1 and (archived := lookup_full_corpus(None, text, key)) is not None:
        return archived if archived != text else raw
    if len(pieces) == 1:
        clauses = SLANG_BOUNDARY.split(text)
        slang_changed = False
        for i in range(0, len(clauses), 2):
            clause = clauses[i]
            if not clause or (key != RAW_STYLE and _key(clause) in LEXICON):
                continue
            if (new := slang_clause(clause, key)) is not None:
                clauses[i] = new
                slang_changed = True
        if slang_changed:
            # Give untouched known clauses their regular style in mixed messages.
            if key != RAW_STYLE:
                for i in range(0, len(clauses), 2):
                    if (entry := LEXICON.get(_key(clauses[i]))) is not None:
                        clauses[i] = _with_case(clauses[i], entry[STYLE_COLUMN[key]])
            return "".join(clauses)
    if len(pieces) == 1:
        if (contextual := stylize_context(text, key)) is not None:
            return (stylize_productive(text, key) or contextual) if "?" in text else contextual
    if key == RAW_STYLE:
        if len(pieces) != 1:
            return raw
        return stylize(raw, "bold")
    index = STYLE_COLUMN[key]
    found = False
    offset = 0

    for j, piece in enumerate(pieces):
        start = offset
        offset += len(piece)
        if j % 2:
            continue
        def choose(match):
            nonlocal found
            value = match.group()
            alias = _key(value)
            if alias in STANDALONE:
                if not (CLAUSE_WORD.fullmatch(text[:start + match.start()]) and
                        CLAUSE_WORD.fullmatch(text[start + match.end():])):
                    return value
            else:
                before = text[:start + match.start()]
                if not (CLAUSE_WORD.fullmatch(before) or CLAUSE_BREAK.search(before) or
                        ("," in before and before.rstrip().endswith(","))):
                    return value
            after = text[start + match.end():]
            # Do not replace the first half of a sentence if a longer
            # grammatical construction follows that the dictionary didn't cover.
            if re.match(r"[ \t]+[а-яёa-z]", after, re.IGNORECASE):
                return value
            found = True
            return _with_case(value, LEXICON[alias][index])
        pieces[j] = PHRASE_MATCH.sub(choose, piece)

    if found:
        return "".join(pieces)
    if len(pieces) == 1:
        expanded = stylize_productive(text, key)
        if expanded is not None:
            return expanded
    return raw
