"""Activate the verified archive without overwriting user data."""
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from daruv_corpus_reader import active_path, lookup

SIZE = 967_524_352
DIGEST = "bc33ea21c5594c75385216c697b0fa4f147f83f6011fd2d063adc6614e18f35a"
PART = 48 * 1024 * 1024
EXAMPLE = "Закинь голосовуху до 08:00 07.12.2026"
EXPECTED = "Пришли, пожалуйста, голосовуху до 08:00 07.12.2026"

def activate():
    destination=active_path()
    folder=destination.parent
    if destination.exists():
        if destination.stat().st_size==SIZE and lookup(destination, EXAMPLE, "cute")==EXPECTED:
            print("Corpus already active; no files changed.")
            return
        raise RuntimeError("The destination already exists. Left untouched.")
    parts=[folder/f"corpus-v1-part-{i:02}.bin" for i in range(20)]
    expected_sizes=[PART]*19 + [SIZE-19*PART]
    for part,size in zip(parts,expected_sizes):
        if not part.is_file() or part.stat().st_size!=size:
            raise RuntimeError(f"Missing or incomplete upload: {part.name}")
    if shutil.disk_usage(folder).free<SIZE+128*1024*1024:
        raise RuntimeError("Not enough free disk for a verified one-file install.")
    marker=hashlib.sha256()
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=folder,prefix=".corpus-pending-",delete=False) as out:
            temp=Path(out.name)
            for part in parts:
                with part.open("rb") as src:
                    while data:=src.read(4<<20):
                        out.write(data)
                        marker.update(data)
        if marker.hexdigest()!=DIGEST or temp.stat().st_size!=SIZE:
            raise RuntimeError("Corpus integrity mismatch: no files replaced.")
        if lookup(temp,EXAMPLE,"cute")!=EXPECTED:
            raise RuntimeError("Corpus lookup failed; no files replaced.")
        # Do not silently overwrite an existing DB, even during a parallel run.
        temp.chmod(0o644)
        destination.hardlink_to(temp)
        for part in parts:
            part.unlink()
        print(f"Corpus active: {SIZE} bytes, SHA-256 verified; staging cleaned.")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

if __name__=="__main__":
    activate()
