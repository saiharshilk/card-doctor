"""Package the add-on as card_doctor.ankiaddon for installing or uploading.

Usage: python scripts/build.py
Then in Anki: Tools > Add-ons > Install from file...
"""

from __future__ import annotations

import json
import re
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "addon"
OUT = ROOT / "dist" / "card_doctor.ankiaddon"
SKIP_PARTS = {"__pycache__", "meta.json"}


def version() -> str:
    text = (ROOT / "pyproject.toml").read_text()
    return re.search(r'^version = "([^"]+)"', text, re.MULTILINE).group(1)


def main() -> None:
    OUT.parent.mkdir(exist_ok=True)
    manifest = json.loads((SOURCE / "manifest.json").read_text())
    manifest["human_version"] = version()
    manifest["mod"] = int(time.time())
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        # Anki looks for manifest.json at the top level of the file.
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        for path in sorted(SOURCE.rglob("*")):
            rel = path.relative_to(SOURCE)
            if path.is_dir() or SKIP_PARTS & set(rel.parts) or rel.name == "manifest.json":
                continue
            if path.suffix == ".pyc":
                continue
            zf.write(path, rel)
    print(f"Wrote {OUT.relative_to(ROOT)} (version {version()})")


if __name__ == "__main__":
    main()
