"""The legal gate: the only place that shapes what a tool returns.

The graph store returns full letter text. None of it leaves the gateway except a passage's
existing public excerpt, and only from ``find_where_he_wrote``. The rules, each tested in
``tests/test_legal.py``:

1. No passage text beyond an existing public excerpt. An excerpt is cut to 90 words, and one
   answer holds at most ``ANSWER_EXCERPT_WORDS`` excerpt words in all.
2. Sayings are pointers and our own label. Their wording, their summary and any excerpt stay out.
3. Partnership-era items (1957 to 1970) and the early-years notes stay out unless
   ``BUFFETT_KG_EARLY_YEARS`` is on. Partnership letters themselves (pointers and excerpts) stay
   out whatever the switch says.
4. Labels, summaries, section headings and measurement notes come from the open release, which
   checked them against every letter passage. Text in the graph database is never passed on.
5. Link reasons, link qualifiers and evidence quotes never leave the gateway.
6. Every answer carries a provenance line and the disclaimer, and fits in ``ANSWER_MAX_CHARS``.
7. A last check drops any string longer than 90 words, wherever it sits in the answer.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

from . import config
from .public_index import BLOCKED_ORIGINS, PublicIndex, partnership_year

SAYING_TYPES = {"Maxim"}
_WORD = re.compile(r"\S+")


def words(text: str) -> list[str]:
    return _WORD.findall(text or "")


class ExcerptBudget:
    """Excerpt words left in one answer."""

    def __init__(self, total: int | None = None):
        self.left = config.ANSWER_EXCERPT_WORDS if total is None else total

    def take(self, text: str) -> tuple[str | None, bool]:
        """The excerpt as it may be returned (at most 90 words and what is left of the budget), and
        whether it was cut. None when the budget is spent."""
        parts = words(text)
        room = min(config.EXCERPT_MAX_WORDS, self.left)
        if room <= 0 or not parts:
            return None, bool(parts)
        cut = len(parts) > room
        kept = parts[:room]
        self.left -= len(kept)
        # The mark of a cut joins the last word, so the text never counts more than ``room`` words.
        return " ".join(kept) + ("\u2026" if cut else ""), cut


class View:
    """Shapes items, links, pointers and excerpts for one answer."""

    def __init__(self, index: PublicIndex, store: Any):
        self.index = index
        self.store = store
        self.budget = ExcerptBudget()

    # --- pointers --------------------------------------------------------------------------
    def document_ref(self, document_id: Any) -> dict[str, Any] | None:
        doc = self.index.document(document_id)
        if doc is None:
            return None
        return {"document_id": doc["id"], "title": doc.get("title"), "year": doc.get("report_year"),
                "source_url": doc.get("official_url")}

    def pointer(self, passage_id: Any, start: Any = None, end: Any = None) -> dict[str, Any] | None:
        """Where a passage (or a span inside it) sits. Never its words."""
        p = self.index.passage(passage_id)
        if p is None:
            return None
        doc = self.index.document(p.get("document_id")) or {}
        url = doc.get("official_url")
        page = p.get("page_number")
        if url and page and url.lower().split("#")[0].endswith(".pdf"):
            url = f"{url.split('#')[0]}#page={page}"
        out: dict[str, Any] = {
            "document_id": p.get("document_id"),
            "document": doc.get("title"),
            "year": doc.get("report_year"),
            "section": p.get("section_heading"),
            "paragraph": p.get("paragraph_number"),
            "page": page,
            "passage_id": p["id"],
            "source_url": url,
        }
        if isinstance(start, int) and isinstance(end, int) and 0 <= start < end:
            out["char_start"], out["char_end"] = start, end
            if isinstance(p.get("char_start"), int):
                out["doc_char_start"], out["doc_char_end"] = p["char_start"] + start, p["char_start"] + end
        return out

    def pointers(self, refs: Iterable[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
        """Evidence refs as pointers, one per passage, the quote dropped."""
        out, seen = [], set()
        for ref in refs:
            pid = ref.get("passage_id")
            if not pid or pid in seen:
                continue
            ptr = self.pointer(pid, ref.get("start"), ref.get("end"))
            if ptr is None:
                continue
            seen.add(pid)
            out.append(ptr)
            if len(out) >= limit:
                break
        return out

    async def excerpt(self, passage_id: str) -> dict[str, Any] | None:
        """The passage's existing public excerpt, cut to the caps, or None."""
        if self.index.passage(passage_id) is None:
            return None
        ex = await self.store.excerpt_for(passage_id)
        if ex is None or not (ex.text or "").strip():
            return None
        text, cut = self.budget.take(ex.text)
        if text is None:
            return {"text": None, "note": "Excerpt left out: this answer reached its excerpt limit."}
        return {"text": text, "words": len(words(text)), "cut": cut,
                "note": "Buffett's words, from the public excerpt. Quote no more than this, and cite the pointer."}

    # --- items ----------------------------------------------------------------------------
    def card(self, item_id: Any, *, brief: bool = False) -> dict[str, Any] | None:
        """An item in our own words, from the release. None when the release does not hold it."""
        row = self.index.item(item_id)
        if row is None:
            return None
        props = row.get("properties") or {}
        out: dict[str, Any] = {"id": row["id"], "type": row["type"], "label": row["label"]}
        if row["type"] not in SAYING_TYPES and row.get("summary"):
            out["summary"] = row["summary"]
        if row.get("report_year") is not None:
            out["year"] = row["report_year"]
        if brief:
            return out
        out["origin"] = row.get("origin")
        out["status"] = row.get("status")
        for k in ("first_year", "last_year", "doc_count", "evidence_count", "name", "aliases", "tier"):
            if props.get(k) is not None:
                out[k] = props[k]
        if props.get("theme_id") and self.index.item(props["theme_id"]):
            out["theme"] = {"id": props["theme_id"], "label": self.index.label(props["theme_id"])}
        if props.get("parent_id") and self.index.item(props["parent_id"]):
            out["parent"] = {"id": props["parent_id"], "label": self.index.label(props["parent_id"])}
        return out

    def visible(self, entity: Any) -> bool:
        return entity is not None and self.index.item(getattr(entity, "id", None)) is not None

    def link(self, link: Any, from_id: str) -> dict[str, Any] | None:
        """A link seen from ``from_id``: its type, direction, year and the other end's label.
        Its reason, qualifiers and evidence quotes stay out."""
        if getattr(link, "origin", None) in BLOCKED_ORIGINS:
            return None
        if not config.EARLY_YEARS_ENABLED and partnership_year(getattr(link, "report_year", None)):
            return None
        other = link.target if link.source == from_id else link.source
        if self.index.item(link.source) is None or self.index.item(link.target) is None:
            return None
        out = {"type": link.type, "direction": "out" if link.source == from_id else "in",
               "other": self.card(other, brief=True)}
        if getattr(link, "report_year", None) is not None:
            out["year"] = link.report_year
        refs = list(getattr(link, "evidence_refs", None) or [])
        if refs:
            out["evidence"] = self.pointers(refs, 1)
        return out

    async def evidence(self, item_id: str, *, embedding: Any = None, limit: int = 3) -> list[dict[str, Any]]:
        """An item's best evidence as pointers (the store's ranking when it has one)."""
        refs: list[dict[str, Any]] = []
        ranked = getattr(self.store, "ranked_evidence", None)
        if ranked is not None:
            refs = await ranked(item_id, embedding=embedding, limit=max(limit * 3, 6))
        if not refs:
            refs = await self.store.evidence_for(item_id)
        return self.pointers(refs, limit)


# --- the answer ------------------------------------------------------------------------------

def provenance_line(index: PublicIndex) -> str:
    return (f"Buffett Legacy Open Knowledge Graph, release {index.release}, graph build {index.graph_build_id}, "
            f"by Lightning Studios. Labels and summaries are ours; excerpts are Buffett's words. Data CC BY 4.0.")


def _drop_long_strings(value: Any) -> tuple[Any, int]:
    """Rule 7: no string longer than 90 words, wherever it sits. Returns the value and the count dropped."""
    if isinstance(value, str):
        return (None, 1) if len(words(value)) > config.EXCERPT_MAX_WORDS else (value, 0)
    if isinstance(value, dict):
        out, n = {}, 0
        for k, v in value.items():
            out[k], m = _drop_long_strings(v)
            n += m
        return out, n
    if isinstance(value, list):
        out_list, n = [], 0
        for v in value:
            x, m = _drop_long_strings(v)
            n += m
            out_list.append(x)
        return out_list, n
    return value, 0


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str))


def _longest_list(value: Any, path: tuple = ()) -> tuple[int, tuple] | None:
    """The path of the list (with 2 or more members) that takes the most characters."""
    best: tuple[int, tuple] | None = None
    if isinstance(value, list) and len(value) > 1:
        best = (_size(value), path)
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for k, v in children:
        if isinstance(v, (dict, list)):
            cand = _longest_list(v, path + (k,))
            if cand and (best is None or cand[0] > best[0]):
                best = cand
    return best


def _at(value: Any, path: tuple) -> Any:
    for k in path:
        value = value[k]
    return value


def cap(payload: dict[str, Any], limit: int | None = None) -> dict[str, Any]:
    """Cut the longest lists, from the end, until the answer fits. Marks ``truncated``."""
    limit = limit or config.ANSWER_MAX_CHARS
    cut = 0
    if _size(payload) > limit:
        room = limit - 200  # space for the note that says the answer was cut
        while _size(payload) > room:
            found = _longest_list(payload)
            if found is None:
                break
            _at(payload, found[1]).pop()
            cut += 1
    if _size(payload) > limit:
        return {"tool": payload.get("tool"), "items": [], "truncated": True,
                "notes": ["The answer was too large to return. Narrow the question or lower the limit."],
                "provenance": payload.get("provenance"), "disclaimer": payload.get("disclaimer")}
    if cut:
        payload["truncated"] = True
        payload.setdefault("notes", []).append(
            f"The answer was cut to fit the size limit ({cut} entries left out). Lower the limit or narrow the question.")
    return payload


def finish(tool: str, index: PublicIndex, body: dict[str, Any], notes: list[str] | None = None) -> dict[str, Any]:
    """Every tool's answer goes through here: rule 7, then the provenance line, then the size cap."""
    body, dropped = _drop_long_strings(body)
    payload: dict[str, Any] = {"tool": tool, **body}
    payload["notes"] = list(notes or [])
    if dropped:
        payload["notes"].append(f"{dropped} long text fields were left out.")
    payload["provenance"] = provenance_line(index)
    payload["disclaimer"] = config.DISCLAIMER
    return cap(payload)
