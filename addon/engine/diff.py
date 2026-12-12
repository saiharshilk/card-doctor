"""Word-level before/after view of a field, as HTML."""

from __future__ import annotations

import html
import re
from difflib import SequenceMatcher

from .text import strip_html

# Whitespace, words, and single punctuation marks, so "nerve" -> "nerve,"
# shows as an added comma rather than a changed word.
_TOKEN = re.compile(r"\s+|\w+|[^\w\s]", re.UNICODE)

DEL_STYLE = "background:#fdd;color:#900;text-decoration:line-through"
INS_STYLE = "background:#dfd;color:#060"


def word_diff(old_html: str, new_html: str) -> str:
    """Highlight removed words in red and added words in green."""
    old = _TOKEN.findall(strip_html(old_html).replace("\n", " ⏎ "))
    new = _TOKEN.findall(strip_html(new_html).replace("\n", " ⏎ "))
    out: list[str] = []
    for op, a1, a2, b1, b2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(html.escape("".join(old[a1:a2])))
            continue
        if op in ("delete", "replace"):
            out.append(f"<span style='{DEL_STYLE}'>{html.escape(''.join(old[a1:a2]))}</span>")
        if op in ("insert", "replace"):
            out.append(f"<span style='{INS_STYLE}'>{html.escape(''.join(new[b1:b2]))}</span>")
    return "".join(out)
