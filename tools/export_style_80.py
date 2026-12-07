#!/usr/bin/env python3
"""Build a mobile-friendly 80 MB resource from Daruv and licensed OpenCorpora data.

Build-time only: pip install pymorphy3==2.0.6 pymorphy3-dicts-ru==2.4.417150.4580142
"""
import argparse
from collections import deque
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from daruv_style_slang import FORMS
from daruv_style_bank import ASSET

CREDIT = """Словарь Daruv: 80 МБ в распакованном виде.
Daruv-фразы.tsv: формы разговорных реплик и типы преобразования Daruv.
Daruv-сленг-и-мат.tsv: варианты коротких реплик, включая опциональный стиль с матом.
Русские-словоформы.tsv: грамматические формы и начальные слова для справки и расширения словаря.
Наличие слова здесь не означает, что Daruv будет автоматически заменять его синонимом.
Источник отдельного файла словоформ: Открытый корпус русского языка (OpenCorpora),
https://opencorpora.org/, ревизия 417150, пакет pymorphy3-dicts-ru 2.4.417150.4580142.
Изменения: выгрузка в UTF-8 TSV, выборка по всем буквам, исключение имён и именных меток,
объединение записей с одинаковыми словоформой и леммой, оставлены части речи.
Распространяется по Creative Commons Attribution-ShareAlike 3.0 Unported:
https://creativecommons.org/licenses/by-sa/3.0/
"""

def build(output):
    import gzip
    import pymorphy3
    morph = pymorphy3.MorphAnalyzer(result_type=None)
    phrases = gzip.decompress(ASSET.read_bytes())
    slang = ("входная_фраза\tнейтрально\tразговорно\tс_матом\n" +
             "".join(k + "\t" + "\t".join(v) + "\n" for k,v in sorted(FORMS.items()))).encode()
    streams = deque(iter(morph.iter_known_word_parses(prefix=c))
                    for c in "абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
    skip = {"Name", "Surn", "Patr", "Abbr", "Orgn", "Geox", "Erro"}
    names = {stream: None for stream in streams}
    header = "словоформа\tначальная_форма\tчасть_речи\n".encode()
    size = len(phrases) + len(slang) + len(header)
    entries = 0
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
        out.writestr("Daruv-фразы.tsv", phrases)
        out.writestr("Daruv-сленг-и-мат.tsv", slang)
        out.writestr("Открыть.txt", CREDIT)
        with out.open("Русские-словоформы.tsv","w") as data:
            data.write(header)
            batch = bytearray()
            while streams and size < 80_000_000:
                stream = streams.popleft()
                for word, tag, lemma, *_ in stream:
                    rowkey = (word,lemma,tag.POS)
                    if names[stream] == rowkey or not tag.POS or skip.intersection(tag.grammemes):
                        continue
                    names[stream] = rowkey
                    row = f"{word}\t{lemma}\t{tag.POS}\n".encode()
                    batch.extend(row)
                    size += len(row)
                    entries += 1
                    streams.append(stream)
                    break
                if len(batch) >= 1_000_000:
                    data.write(batch)
                    batch.clear()
            data.write(batch)
    if size < 80_000_000:
        raise ValueError(f"Only {size} bytes")
    print(f"{entries:,} morphology rows, {size:,} bytes in TSVs")

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output",type=Path)
    build(cli.parse_args().output)
