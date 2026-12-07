"""Small context rules for new vocabulary without guessing its meaning."""
import re

# An opening with a known meaning, followed by any vocabulary. Keep the rest
# unchanged, including inflections, subjects, facts, and sentence modality.
RULES = (
    (r"(?:мне кажется|на мой взгляд|по-моему),\s+", {
        "funny":"Как по мне, ", "cute":"Мне кажется, ", "confident":"На мой взгляд, ",
        "cold":"По-моему, ", "kind":"Мне кажется, ", "smart":"На мой взгляд, ",
        "beautiful":"Как мне видится, ", "bold":"Как по мне, ", "lazy":"По-моему, ",
        "gentle":"Мне кажется, ", "bold_raw":"Как по мне, "}),
    (r"(?:если честно|по правде говоря|честно говоря),\s+", {
        "funny":"Если начистоту, ", "cute":"Честно говоря, ", "confident":"Скажу прямо: ",
        "cold":"Честно говоря, ", "kind":"Если честно, ", "smart":"Честно говоря, ",
        "beautiful":"Признаться, ", "bold":"Если начистоту, ", "lazy":"Честно, ",
        "gentle":"Если говорить честно, ", "bold_raw":"Если начистоту, "}),
    (r"можешь\s+(.+?)[?？](?=[!?.…]*$)", {
        "cute":"Можешь, пожалуйста, ", "kind":"Можешь, пожалуйста, ", "gentle":"Можешь, пожалуйста, "}),
    (r"(?:это|вот это)\s+(?:очень|реально)\s+(?:круто|классно|здорово|хорошо)(?=[!.…]*$)", {
        "funny":"Вот это пушка", "cute":"Вот это здорово",
        "confident":"Это очень круто", "cold":"Это очень хорошо", "kind":"Это здорово",
        "smart":"Это действительно хорошо", "beautiful":"Это замечательно", "bold":"Это огонь",
        "lazy":"Очень даже топ", "gentle":"Это правда здорово", "bold_raw":"Это охуенно"}),
    (r"(?:нифига|нихуя|совсем)\s+не\s+(?:понимаю|врубаюсь|въезжаю)\s+(.+)", {
        "cute":"Совсем не понимаю ", "confident":"Совсем не понимаю ", "cold":"Совсем не понимаю ",
        "kind":"Совсем не понимаю ", "smart":"Не могу разобраться ", "beautiful":"Пока не понимаю ",
        "bold":"Вообще не понимаю ", "lazy":"Вообще не врубаюсь ", "gentle":"Совсем не понимаю ",
        "funny":"Вообще не врубаюсь ", "bold_raw":"Нихуя не понимаю "}),
)

COMPILED = tuple((re.compile(spec,re.I), variants) for spec,variants in RULES)
QUESTION = COMPILED[2][0]
NEGATIVE = COMPILED[-1][0]


def stylize_context(text, style):
    if not text or len(text) > 500 or "\n" in text:
        return None
    for regex, variants in COMPILED:
        alternate = variants.get(style)
        if alternate is None or (match := regex.match(text)) is None:
            continue
        if regex is QUESTION:
            tail = match[1]
            # Do not strip the source speaker's negation, rename addressees,
            # or swap the grammatical gender of «не мог бы».
            if "пожалуйста" in tail.casefold():
                continue
            if re.search(r"[,():;.!?]", tail) or re.match(r"ли\b",tail,re.I):
                continue
            return text[:6] + ", пожалуйста, " + tail + text[match.end(1):]
        if regex is NEGATIVE:
            if re.search(r"[.!?…]", match[1].rstrip(".!?…")):
                continue
            if re.match(r"в(?:о)?\s+",match[1],re.I):
                if style == "bold_raw":
                    alternate = "Нихуя не врубаюсь "
                elif style not in {"funny", "lazy"}:
                    alternate = "Совсем не могу вникнуть "
        if text[0].islower():
            alternate = alternate[0].lower() + alternate[1:]
        return alternate + text[match.start(1) if regex is NEGATIVE else match.end():]
    return None
