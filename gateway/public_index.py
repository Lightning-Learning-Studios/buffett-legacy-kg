"""The open release, loaded into memory: the gateway's only source of text in its own voice.

The release (``python -m oracle_kg.open_release build``) keeps an item only when its id, label and
summary pass the wording checks against every letter passage. The gateway reads the same files.
So it can never say more about an item than the public data files say:

* An item the release left out (a Partnership-era note, an item whose id repeats letter words)
  does not exist for the gateway, even when the graph database still holds it.
* An item's label and summary come from the release, never from the database.
* A passage's section heading, paragraph and page come from the release's passage pointers.
* A measurement's note (``basis``) comes from the release, which leaves out the notes that failed.

The files it reads: ``nodes.jsonl``, ``passages.jsonl``, ``documents.jsonl``, ``metrics.jsonl``,
``measurements.jsonl``, ``manifest.json`` and, only when the release holds it, ``early_years.jsonl``.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config

logger = logging.getLogger("buffett_kg")

# Item types that are not ideas: the release lists them as nodes, the gateway does not.
NOT_ITEMS = {"Passage", "Document", "Measurement", "Metric"}
# Origins that never leave the gateway (the release drops them too).
BLOCKED_ORIGINS = {"distilled", "session"}
# Item properties the gateway may pass on. All are ids, years, counts or enums.
ITEM_PROPS = (
    "speaker_id", "reporting_writer_id", "theme_id", "parent_id", "tier", "letter_years", "first_year",
    "last_year", "doc_count", "evidence_count", "told_in", "is_principle", "valence", "recurrence", "form", "mode",
    "later_assessment_year", "salience", "name", "aliases",
)


def _read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def passage_key(value: Any) -> Any:
    """A passage id in the release's form: ``letter-2016:p0005-8edd5ce6``. The graph's older form
    ``passage:letter-2016.p0005-8edd5ce6`` is converted."""
    if isinstance(value, str) and value.startswith("passage:"):
        return value[len("passage:"):].replace(".", ":", 1)
    return value


def partnership_year(year: Any) -> bool:
    return isinstance(year, int) and config.PARTNERSHIP_FIRST_YEAR <= year <= config.PARTNERSHIP_LAST_YEAR


@dataclass
class PublicIndex:
    release: str = "unknown"
    graph_build_id: str = "unknown"
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    passages: dict[str, dict[str, Any]] = field(default_factory=dict)
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)
    measurements: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # metric id -> rows
    early_years: list[dict[str, Any]] = field(default_factory=list)
    children: dict[str, list[str]] = field(default_factory=dict)  # parent id -> child ids, browse order
    counts: dict[str, int] = field(default_factory=dict)

    # --- items ---------------------------------------------------------------------------
    def item(self, item_id: Any) -> dict[str, Any] | None:
        """The public record of an item, or None when the release does not hold it."""
        if not isinstance(item_id, str):
            return None
        row = self.items.get(item_id)
        if row is None:
            return None
        if row.get("origin") in BLOCKED_ORIGINS:
            return None
        if not config.EARLY_YEARS_ENABLED and partnership_year(row.get("report_year")):
            return None
        return row

    def label(self, item_id: Any) -> str | None:
        row = self.item(item_id)
        return row["label"] if row else None

    # --- documents and passages ------------------------------------------------------------
    def document(self, document_id: Any) -> dict[str, Any] | None:
        doc = self.documents.get(document_id) if isinstance(document_id, str) else None
        if doc is None:
            return None
        # Partnership letters are never pointed to or excerpted, whatever BUFFETT_KG_EARLY_YEARS says.
        # They are not among the letters Berkshire Hathaway publishes. The switch only lets our
        # own-words notes through.
        if doc.get("kind") == "partnership_letter" or partnership_year(doc.get("report_year")):
            return None
        return doc

    def passage(self, passage_id: Any) -> dict[str, Any] | None:
        row = self.passages.get(passage_key(passage_id))
        if row is None or self.document(row.get("document_id")) is None:
            return None
        return row

    # --- early years -------------------------------------------------------------------------
    def early_notes(self) -> list[dict[str, Any]]:
        return list(self.early_years) if config.EARLY_YEARS_ENABLED else []


def _slim(n: dict[str, Any]) -> dict[str, Any]:
    props = n.get("properties") or {}
    out = {
        "id": n["id"],
        "type": n.get("type"),
        "label": n.get("label") or n["id"],
        "summary": n.get("summary"),
        "origin": n.get("origin"),
        "status": n.get("status"),
        "report_year": n.get("report_year"),
    }
    kept = {k: props[k] for k in ITEM_PROPS if props.get(k) is not None}
    occ = [{"passage_id": o.get("passage_id"), "year": o.get("report_year")} for o in props.get("occurrences") or []
           if isinstance(o, dict) and o.get("passage_id")]
    if occ:
        kept["occurrences"] = occ
    explore = props.get("explore")
    if isinstance(explore, dict):
        kept["browse"] = {k: explore[k] for k in ("kind", "depth", "count", "first_year", "last_year", "has_timeline")
                          if k in explore}
    out["properties"] = kept
    if isinstance(n.get("event_time"), dict):
        out["event_time"] = n["event_time"]
    return out


def load(data_dir: Path | None = None) -> PublicIndex:
    """Read the release's data files. A missing folder gives an empty index (and /ready says so)."""
    root = Path(data_dir or config.DATA_DIR)
    idx = PublicIndex()
    if not (root / "nodes.jsonl").is_file():
        logger.warning("public index: no release data in %s", root)
        return idx
    manifest_path = root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        idx.release = str(manifest.get("release") or "unknown")
        idx.graph_build_id = str(manifest.get("graph_build_id") or "unknown")
    for n in _read_jsonl(root / "nodes.jsonl"):
        if n.get("type") in NOT_ITEMS or n.get("origin") in BLOCKED_ORIGINS:
            continue
        idx.items[n["id"]] = _slim(n)
    for p in _read_jsonl(root / "passages.jsonl"):
        idx.passages[p["id"]] = p
    for d in _read_jsonl(root / "documents.jsonl"):
        idx.documents[d["id"]] = d
    if (root / "metrics.jsonl").is_file():
        for m in _read_jsonl(root / "metrics.jsonl"):
            idx.metrics[m["metric_id"]] = m
    if (root / "measurements.jsonl").is_file():
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for m in _read_jsonl(root / "measurements.jsonl"):
            grouped[m["metric_id"]].append(m)
        idx.measurements = dict(grouped)
    if (root / "early_years.jsonl").is_file():
        idx.early_years = list(_read_jsonl(root / "early_years.jsonl"))
    children: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for item in idx.items.values():
        if item["type"] == "Principle" and not item["properties"].get("parent_id"):
            # A principle's id starts with its theme's slug: principle:<theme slug>.<name>.
            theme = "theme:" + item["id"][len("principle:"):].split(".", 1)[0]
            if theme in idx.items:
                item["properties"]["parent_id"] = theme
        parent = item["properties"].get("parent_id")
        if parent:
            children[parent].append((-(item["properties"].get("salience") or 0.0), item["id"]))
    idx.children = {k: [i for _, i in sorted(v)] for k, v in children.items()}
    idx.counts = {
        "items": len(idx.items), "passages": len(idx.passages), "documents": len(idx.documents),
        "metrics": len(idx.metrics), "measurements": sum(len(v) for v in idx.measurements.values()),
    }
    logger.info("public index: release %s, %d items", idx.release, len(idx.items))
    return idx


_index: PublicIndex | None = None


def get() -> PublicIndex:
    global _index
    if _index is None:
        _index = load()
    return _index


def set_index(index: PublicIndex | None) -> None:
    """For tests."""
    global _index
    _index = index
