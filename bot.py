"""Emergency bootstrap: loads last known-good bot.py from Git history."""
import runpy
import sys
import tempfile
import urllib.request
from pathlib import Path

URL = (
    "https://raw.githubusercontent.com/v47841461-star/Daruv/"
    "be06247557209c629221cc0efaf516e69b525b9a/bot.py"
)

def main() -> None:
    data = urllib.request.urlopen(URL, timeout=60).read()
    tmp = Path(tempfile.gettempdir()) / "daruv_bot_restored.py"
    tmp.write_bytes(data)
    sys.argv[0] = str(tmp)
    runpy.run_path(str(tmp), run_name="__main__")

if __name__ == "__main__":
    main()
