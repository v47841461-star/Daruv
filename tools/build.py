"""Reproducible, offline two-file edition for hosts that accept only the two scripts."""

import base64
import io
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "access",
    "acquisition",
    "auto",
    "catalog",
    "commands",
    "config",
    "downloads",
    "guest",
    "history",
    "inline",
    "miniapp_server",
    "newcomers",
    "partners",
    "preferences",
    "reminders",
    "retention",
    "rules",
    "storage",
    "voice",
    "welcome",
)
WEB_FILES = (
    "Manrope-OFL.txt",
    "manrope.woff2",
    "index.html",
    "partners.html",
    "split.widget.html",
    "app.css",
    "theme.css",
    "app.js",
    "theme.js",
    "motion.js",
    "labs.js",
    "plans.js",
    "history.js",
    "logo.png",
    "daruv.webp",
    "bubble.webp",
    "gift.webp",
    "wand.webp",
    "film.webp",
    "styles.webp",
    "dice.webp",
    "die.webp",
    "mascot.webp",
    "props.webp",
    "hug.mp4",
    "hug-cover.jpg",
)
BANNERS = tuple(f"Daruv-{i}.mp4" for i in range(1, 6))


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    if out.resolve() == ROOT:
        raise ValueError("Choose a separate output directory")
    modules = [ROOT / f"daruv_{name}.py" for name in MODULES]
    # Explicit public resources only. A DB, a local export or an .env can never enter this archive.
    resources = [ROOT / name for name in BANNERS] + [
        ROOT / "web" / name for name in WEB_FILES
    ]
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as bundle:
        for item in modules + resources:
            if (
                item.is_symlink()
                or not item.is_file()
                or ROOT not in item.resolve().parents
            ):
                raise ValueError(f"Missing or invalid build input: {item.name}")
            data = item.read_bytes()
            if item.suffix == ".py":
                compile(data, item.name, "exec")
            info = zipfile.ZipInfo(item.name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    payload = base64.b85encode(blob.getvalue())
    header = (
        "# Generated offline by tools/build.py\n_MODULE_NAMES = "
        + repr(tuple(p.stem for p in modules))
        + "\n_BUNDLE = (\n"
    )
    header += (
        "".join(f"    {payload[i : i + 100]!r}\n" for i in range(0, len(payload), 100))
        + ")\n"
    )
    loader = (ROOT / "tools/bundle_loader.txt").read_text(encoding="utf-8")
    template = (ROOT / "miniappdaruv.py").read_text(encoding="utf-8")
    disk_reader = '(Path(__file__).resolve().parent / "web" / name).read_bytes()'
    if template.count(disk_reader) != 1:
        raise ValueError("Resource loader changed. Update the portable build.")
    code = (
        header
        + loader
        + "\n"
        + template.replace(disk_reader, "_bundle.archive.read(name)")
    )
    compile(code, "miniappdaruv.py", "exec")
    compile((ROOT / "bot.py").read_bytes(), "bot.py", "exec")
    (out / "miniappdaruv.py").write_text(code, encoding="utf-8", newline="\n")
    shutil.copyfile(ROOT / "bot.py", out / "bot.py")


if __name__ == "__main__":
    build(ROOT / "dist")
