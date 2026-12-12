"""Write the screenshot mock deck to an .apkg, for trying Card Doctor by hand.

Import the file into a new, throwaway Anki profile (File -> Switch Profile ->
Add), never into your own collection. It includes review history, so the
cards show up under Card Doctor's default search (-is:suspended -is:new).

Usage: pip install anki; python scripts/make_mock_apkg.py [out.apkg]
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist" / "card_doctor_mock.apkg").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    # mock_deck imports card_doctor.engine; the engine has no Anki GUI imports.
    tmp = Path(tempfile.mkdtemp(prefix="card-doctor-apkg-"))
    (tmp / "card_doctor").symlink_to(ROOT / "addon")
    sys.path[:0] = [str(tmp), str(ROOT / "scripts" / "screenshots" / "driver")]

    from anki.collection import Collection, ExportAnkiPackageOptions
    from mock_deck import build

    col = Collection(str(tmp / "collection.anki2"))
    try:
        build(col)
        col.export_anki_package(
            out_path=str(out),
            options=ExportAnkiPackageOptions(with_scheduling=True, with_deck_configs=False,
                                             with_media=False, legacy=False),
            limit=None,
        )
    finally:
        col.close()
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
