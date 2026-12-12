"""Remake the README screenshots inside a real, offscreen Anki window.

Builds the add-on, installs it with a mock deck into a throwaway Anki
profile, opens each window and saves it to docs/. Needs the same setup as
run_e2e.py (pip install "aqt[qt6]" plus Qt's system libraries).

Usage: python scripts/make_screenshots.py [--scale 2]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", default="2", help="Qt scale factor; 2 gives sharp images")
    args = parser.parse_args()

    base = Path(tempfile.mkdtemp(prefix="card-doctor-shots-"))
    shots = base / "shots"
    shots.mkdir()
    addons = base / "addons21"
    addons.mkdir()
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    with zipfile.ZipFile(ROOT / "dist" / "card_doctor.ankiaddon") as z:
        z.extractall(addons / "card_doctor")
    shutil.copytree(ROOT / "scripts" / "screenshots" / "driver", addons / "zz_screenshots")

    env = dict(
        os.environ,
        SHOTS_DIR=str(shots),
        QT_QPA_PLATFORM="offscreen",
        QT_SCALE_FACTOR=args.scale,
        QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --disable-gpu",
    )
    subprocess.run([sys.executable, "-c", (
        "from pathlib import Path; from aqt.profiles import ProfileManager;"
        f"pm = ProfileManager(Path({str(base)!r})); pm.setupMeta();"
        # Anki replaces QT_SCALE_FACTOR with its own UI scale at startup, so set
        # that instead. setLang saves it along with the language.
        f"pm.setUiScale({float(args.scale)}); pm.setLang('en_US'); pm.profiles()"
    )], env=env, check=True)
    subprocess.run([sys.executable, "-c", (
        f"import sys, aqt; sys.argv = ['anki', '-b', {str(base)!r}]; aqt.run()"
    )], env=env, timeout=180)

    log = json.loads((shots / "log.json").read_text()) if (shots / "log.json").exists() else {}
    if "error" in log:
        print(log["error"])
        return 1
    for name in log.get("saved", []):
        shutil.copy(shots / name, ROOT / "docs" / name)
        print("updated docs/" + name)
    shutil.rmtree(base, ignore_errors=True)
    return 0 if log.get("done") else 1


if __name__ == "__main__":
    sys.exit(main())
