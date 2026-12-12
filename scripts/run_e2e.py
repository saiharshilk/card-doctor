"""Run Card Doctor inside a real, offscreen Anki and check what happens.

Needs the Anki desktop app's Python packages and Qt's system libraries:
    pip install "aqt[qt6]"
    sudo apt-get install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 libnss3

Usage: python scripts/run_e2e.py
"""

from __future__ import annotations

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
    base = Path(tempfile.mkdtemp(prefix="card-doctor-e2e-"))
    addons = base / "addons21"
    addons.mkdir()
    # Install from the built .ankiaddon, so a broken package fails here.
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    package = ROOT / "dist" / "card_doctor.ankiaddon"
    subprocess.run([sys.executable, "-c", (
        "import sys, types, zipfile; from aqt.addons import AddonManager;"
        "stub = types.SimpleNamespace(_manifest_schema=AddonManager._manifest_schema);"
        f"z = zipfile.ZipFile({str(package)!r});"
        "m = AddonManager.readManifestFile(stub, z);"
        "sys.exit(0 if m.get('package') == 'card_doctor' else 'Anki rejects the package manifest')"
    )], env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), check=True)
    with zipfile.ZipFile(package) as z:
        z.extractall(addons / "card_doctor")
    shutil.copytree(ROOT / "tests" / "e2e" / "driver_addon", addons / "zz_driver")
    out = base / "result.json"
    env = dict(os.environ, DRIVER_OUT=str(out), QT_QPA_PLATFORM="offscreen",
               QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --disable-gpu")

    # Create the profile and language up front, so Anki skips its first-run dialogs.
    subprocess.run([sys.executable, "-c", (
        "from pathlib import Path; from aqt.profiles import ProfileManager;"
        f"pm = ProfileManager(Path({str(base)!r})); pm.setupMeta(); pm.setLang('en_US');"
        "pm.profiles()  # creates the default profile"
    )], env=env, check=True)
    subprocess.run([sys.executable, "-c", (
        f"import sys, aqt; sys.argv = ['anki', '-b', {str(base)!r}]; aqt.run()"
    )], env=env, timeout=120)

    if not out.exists():
        print("FAIL: the driver add-on wrote nothing")
        return 1
    result = json.loads(out.read_text())
    steps, notes = result["steps"], result.get("notes", {})
    if "error" in steps:
        print(steps["error"]["traceback"])
        return 1
    checks = {
        "Tools menu has Card Doctor": "Card Doctor…" in steps["menu"]["items"],
        "first card shown is the 'children' card": steps["first_card"]["note"] == notes["kids"],
        "answering it buries the 'adults' card": steps["after_answer"]["queues"][notes["adults"]] == -2,
        "unrelated card is shown next": steps["after_answer"]["next_card"] == notes["other"],
        "undo step is still 'Answer Card'": steps["after_answer"]["undo_label"] == "Answer Card",
        "one undo restores every card": set(steps["after_undo"]["queues"].values()) == {0},
        "Card Doctor window opens": steps.get("card_doctor_window", {}).get("opened") is True,
        "a scan runs in real Anki": steps.get("after_scan", {}).get("status", "").startswith("Checked 4 cards"),
        "Progress tab lists the keep-apart link": any(
            row[1] == "Kept apart" for row in steps.get("after_scan", {}).get("progress_rows", [])
        ),
        "the long-answer card is listed": steps.get("after_scan", {}).get("listed") == 1,
        "selecting it shows its details": "The answer is" in steps.get("after_scan", {}).get("details", ""),
        "the scan is saved in the collection": len(steps.get("after_scan", {}).get("saved_scans", [])) == 1,
    }
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    shutil.rmtree(base, ignore_errors=True)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
