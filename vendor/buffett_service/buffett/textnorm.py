# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Text normalization shared by the quote check, the copy guard and exact-phrase search.

Spec 17.1: a quote must match the passage exactly after normalizing spaces, quote marks
and dashes. Nothing else is forgiven: case, punctuation and word order must match.

The cleaned letters contain a few private-use and box-drawing characters that stand for
dashes in the PDF editions (U+F8E7, U+23AF), so they count as dashes here.
"""

from __future__ import annotations

import re
from typing import List, Tuple

_SINGLE = "‘’‚‛′`´"
_DOUBLE = "“”„‟″«»"
_DASHES = "‐‑‒–—―−⎯﹘﹣－"

_CHAR_MAP = {**{c: "'" for c in _SINGLE}, **{c: '"' for c in _DOUBLE}, **{c: "-" for c in _DASHES}}


def _mapped(ch: str) -> str:
    return _CHAR_MAP.get(ch, ch)


def normalize_with_map(text: str) -> Tuple[str, List[int]]:
    """Normalized text and, for each normalized character, its index in ``text``.

    Rules, in order: quote marks become ' or "; every dash becomes "-"; any run of
    whitespace becomes one space; spaces next to a dash are dropped and repeated
    dashes become one, so "costs -- and", "costs—and" and "costs — and" agree.
    Leading and trailing spaces are dropped.
    """
    out: List[str] = []
    pos: List[int] = []
    for i, raw in enumerate(text or ""):
        ch = _mapped(raw)
        if ch.isspace():
            if not out or out[-1] in (" ", "-"):
                continue
            out.append(" ")
            pos.append(i)
            continue
        if ch == "-":
            if out and out[-1] == " ":
                out.pop()
                pos.pop()
            if out and out[-1] == "-":
                continue
        out.append(ch)
        pos.append(i)
    while out and out[-1] == " ":
        out.pop()
        pos.pop()
    return "".join(out), pos


def normalize(text: str) -> str:
    return normalize_with_map(text)[0]


def find_normalized(needle: str, haystack: str) -> List[Tuple[int, int]]:
    """Every (start, end) span in ``haystack`` (original offsets, end exclusive) whose
    normalized text equals the normalized ``needle``."""
    n = normalize(needle)
    if not n:
        return []
    h, pos = normalize_with_map(haystack)
    spans = []
    start = h.find(n)
    while start >= 0:
        end_norm = start + len(n) - 1
        spans.append((pos[start], pos[end_norm] + 1))
        start = h.find(n, start + 1)
    return spans


_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*")


def word_spans(text: str) -> List[Tuple[str, int, int]]:
    """(lower-cased word, start, end) for every word, for the copy guard."""
    return [(m.group(0).lower().replace("’", "'"), m.start(), m.end()) for m in _WORD_RE.finditer(text or "")]


def words(text: str) -> List[str]:
    return [w for w, _, _ in word_spans(text)]


def word_count(text: str) -> int:
    return len((text or "").split())
