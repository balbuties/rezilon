"""Makes the files for a release: dist/app.zip and dist/version.json. Upload them together with dist/Rezilon-Setup.exe.

Run it with:  python pack.py
"""

import hashlib
import json
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
APP, DIST = HERE / "app", HERE / "dist"
VERSION = "1.0.0"
# Things that must never end up in a release, whatever is lying around in the folder.
NEVER = {"memory.md", "about_me.md", "feedback.md", "settings.toml", "fish_key.txt", "notes", "logs", "screenshots", "saved_lines", "models", "body", "model", "model-v8", "venv", ".venv", "__pycache__"}


def main():
    files = [p for p in sorted(APP.rglob("*")) if p.is_file() and not NEVER & set(p.relative_to(APP).parts) and p.suffix not in {".pmx", ".pyc", ".log", ".wav"}]
    DIST.mkdir(exist_ok=True)
    with zipfile.ZipFile(DIST / "app.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            entry = zipfile.ZipInfo(p.relative_to(APP).as_posix(), (2026, 1, 1, 0, 0, 0))      # the same files always make the same zip
            entry.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(entry, p.read_bytes())
    data = (DIST / "app.zip").read_bytes()
    (DIST / "version.json").write_text(json.dumps({"version": VERSION, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}) + "\n", encoding="utf-8")
    print(f"{len(files)} files, {len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
