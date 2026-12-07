"""Read-only, bounded lookup of an exact phrase in the full Daruv corpus."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import zlib

from daruv_storage import resolve_storage_paths

BASENAME = 'corpus-v1.sqlite'

def active_path():
    return resolve_storage_paths().data_dir / 'style-corpus' / BASENAME

STAMP = re.compile(
    r"(?P<slot> до \d\d:\d\d \d\d\.\d\d\.\d{4}"
    r"|(?: на)? \d\d\.\d\d\.\d{4} в \d\d:\d\d)$", re.I
)
COLUMNS = dict.fromkeys(("funny", "bold", "lazy", "bold_raw"), 1)
COLUMNS.update(dict.fromkeys(("cute", "kind", "beautiful", "gentle"), 2))
COLUMNS.update(dict.fromkeys(("confident", "cold", "smart"), 3))

def norm(text):
    return " ".join(text.casefold().replace("ё","е").split())

def split_source(text):
    match = STAMP.search(text)
    if not match:
        return None
    return norm(text[:match.start()]), norm(match["slot"])

def lookup(path, raw, style):
    """Return one archived phrasing, or None without decorative fallback."""
    if style not in COLUMNS or not raw or len(raw)>300 or "\n" in raw:
        return None
    content = raw.rstrip(".!?…")
    suffix = raw[len(content):]
    # The archive has request statements, not yes/no questions. Leave the
    # latter to the existing conservative style engine.
    if "?" in suffix:
        return None
    split = split_source(content)
    if not split:
        return None
    try:
        path = Path(path) if path is not None else active_path()
        if not path.is_file():
            return None
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as db:
            row = db.execute("""SELECT slot.row_position, payload.chunk
              FROM stem JOIN slot ON slot.label = ?
              JOIN payload ON payload.stem_id=stem.id AND payload.block_id=slot.block_id
              WHERE stem.label = ?""", (split[1],split[0])).fetchone()
        if row is None:
            return None
        index, compressed = row
        # The largest real chunks are ~24 KB. Keep a bound even if a local
        # disk write was interrupted or the wrong data file was installed.
        un = zlib.decompressobj()
        block=un.decompress(compressed,128_000)
        if not un.eof or index<0 or index>=64:
            return None
        lines=block.splitlines()
        if index>=len(lines):
            return None
        cols=lines[index].decode("utf-8").split("\t")
        if len(cols)!=4 or norm(cols[0])!=norm(content):
            return None
        out=cols[COLUMNS[style]]
        if raw[0].islower():
            out=out[:1].lower()+out[1:]
        if raw.isupper():
            out=out.upper()
        return out + suffix
    except (OSError, RuntimeError, sqlite3.Error, UnicodeError, zlib.error):
        return None
