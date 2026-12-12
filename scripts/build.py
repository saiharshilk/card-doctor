"""Package the add-on as card_doctor.ankiaddon for installing or uploading.

Usage: python scripts/build.py
Then in Anki: Tools > Add-ons > Install from file...
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "addon"
OUT = ROOT / "dist" / "card_doctor.ankiaddon"
SKIP_PARTS = {"__pycache__", "meta.json"}


def main() -> None:
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(SOURCE.rglob("*")):
            if path.is_dir() or SKIP_PARTS & set(path.relative_to(SOURCE).parts):
                continue
            if path.suffix == ".pyc":
                continue
            zf.write(path, path.relative_to(SOURCE))
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
