# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Graph backend that reads the pipeline's artifact files from one directory.

Set ``BUFFETT_ARTIFACTS_DIR`` to the folder. Every file is optional; a missing file
means an empty layer. The shapes below follow the ingest output in
``a private Lightning folder`` (documents and passages) and the ontology v1
schemas (everything else). The README's "Artifact files" table is the contract.

=========================  ==============================================================
File                       One line holds
=========================  ==============================================================
documents.jsonl            {id, title, kind, report_year, url|official_url,
                           format|source_format, served}
passages.jsonl             {id, document_id, order, text, section_heading, page_start,
                           page_end, para_start, para_end, author, part, start, end}
excerpts.jsonl             {passage_id, excerpt_text|text, char_start, char_end,
                           source_url}  (offsets within the passage)
passage_summaries.jsonl    {passage_id, summary}
entities.jsonl             ontology common fields {id, type, label, description,
                           aliases, origin, evidence_refs, report_year} plus the
                           type's own fields, flat or under "fields"
relationships.jsonl        {id?, from, type, to, origin, evidence_refs, reason,
                           qualifiers, report_year}
evidence.jsonl             {item_id, passage_id, start, end, quote, supports}
measurements.jsonl         {id, metric_id, subject_id, period, value, unit,
                           reported_in_id, printed_value, basis, scale, own_year,
                           source_passage_id, restates_id}
passage_embeddings.jsonl   {passage_id, embedding: [float, ...]}  (or embeddings.jsonl)
=========================  ==============================================================
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from buffett.textnorm import find_normalized

from .base import Document, Entity, Excerpt, Link, Measurement, Passage

logger = logging.getLogger(__name__)

COMMON_ENTITY_KEYS = {
    "id", "type", "label", "description", "aliases", "origin", "evidence_refs",
    "report_year", "fields", "provenance", "status", "event_time", "asserted_as_of", "build_id",
}

_STOP = set(
    "a an and are as at be but by did do does for from had has have he her his how i if in "
    "into is it its me my of on or our over she so than that the their them then there these "
    "they this to was we were what when where which who why will with would you your about "
    "buffett warren berkshire".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> List[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP and len(t) > 1]


def _read_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                logger.warning("[jsonl_store] %s line %d is not JSON; skipped", path.name, n)
    return rows


def _int_or_none(v: Any) -> Optional[int]:
    try:
        return int(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class JsonlStore:
    name = "jsonl"

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.documents: Dict[str, Document] = {}
        self.passages: Dict[str, Passage] = {}
        self.by_document: Dict[str, List[str]] = defaultdict(list)
        self.excerpts: Dict[str, Excerpt] = {}
        self.summaries: Dict[str, str] = {}
        self.entities: Dict[str, Entity] = {}
        self.links_out: Dict[str, List[Link]] = defaultdict(list)
        self.links_in: Dict[str, List[Link]] = defaultdict(list)
        self.link_by_id: Dict[str, Link] = {}
        self.extra_evidence: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.measures: List[Measurement] = []
        self.embeddings: Dict[str, List[float]] = {}
        self._tf: Dict[str, Counter] = {}
        self._df: Counter = Counter()
        self._load()

    # Loading -------------------------------------------------------------------------------

    def _load(self) -> None:
        d = self.dir
        if not d.is_dir():
            raise FileNotFoundError(f"BUFFETT_ARTIFACTS_DIR is not a directory: {d}")
        for r in _read_jsonl(d / "documents.jsonl"):
            fmt = (r.get("source_format") or r.get("format") or "html").lower()
            self.documents[r["id"]] = Document(
                id=r["id"],
                title=r.get("title") or r["id"],
                kind=r.get("kind") or "annual_letter",
                report_year=_int_or_none(r.get("report_year")),
                url=r.get("official_url") or r.get("url"),
                source_format="pdf" if fmt == "pdf" else "html",
                served=bool(r.get("served", r.get("kind") != "partnership_letter")),
            )
        for r in _read_jsonl(d / "passages.jsonl"):
            p = Passage(
                id=r["id"],
                document_id=r["document_id"],
                order=int(r.get("order") or r.get("ord") or 0),
                text=r.get("text") or "",
                section_heading=r.get("section_heading"),
                page_start=_int_or_none(r.get("page_start")),
                page_end=_int_or_none(r.get("page_end")),
                para_start=_int_or_none(r.get("para_start", r.get("paragraph_start"))),
                para_end=_int_or_none(r.get("para_end", r.get("paragraph_end"))),
                author=r.get("author") or r.get("author_label"),
                part=r.get("part") or "body",
                start=_int_or_none(r.get("start")),
                end=_int_or_none(r.get("end")),
            )
            doc = self.documents.get(p.document_id)
            if doc is not None and not doc.served:
                continue  # Partnership letters are never served (spec 5.3)
            self.passages[p.id] = p
            self.by_document[p.document_id].append(p.id)
        for ids in self.by_document.values():
            ids.sort(key=lambda pid: self.passages[pid].order)
        for r in _read_jsonl(d / "excerpts.jsonl"):
            pid = r.get("passage_id")
            text = r.get("excerpt_text") or r.get("text")
            if pid and text:
                self.excerpts[pid] = Excerpt(
                    passage_id=pid,
                    text=text,
                    start=_int_or_none(r.get("char_start", r.get("start"))),
                    end=_int_or_none(r.get("char_end", r.get("end"))),
                    source_url=r.get("source_url"),
                )
        for r in _read_jsonl(d / "passage_summaries.jsonl"):
            if r.get("passage_id") and r.get("summary"):
                self.summaries[r["passage_id"]] = r["summary"]
        for r in _read_jsonl(d / "entities.jsonl"):
            fields = dict(r.get("fields") or {})
            fields.update({k: v for k, v in r.items() if k not in COMMON_ENTITY_KEYS})
            self.entities[r["id"]] = Entity(
                id=r["id"],
                type=r.get("type") or r["id"].split(":", 1)[0].title(),
                label=r.get("label") or r.get("name") or r["id"],
                description=r.get("description") or "",
                aliases=list(r.get("aliases") or []),
                origin=r.get("origin") or "stated",
                evidence_refs=list(r.get("evidence_refs") or []),
                report_year=_int_or_none(r.get("report_year")),
                fields=fields,
            )
        for n, r in enumerate(_read_jsonl(d / "relationships.jsonl")):
            link = Link(
                type=r["type"],
                source=r["from"],
                target=r["to"],
                origin=r.get("origin") or "stated",
                evidence_refs=list(r.get("evidence_refs") or []),
                reason=r.get("reason"),
                qualifiers=dict(r.get("qualifiers") or {}),
                report_year=_int_or_none(r.get("report_year")),
            )
            self.links_out[link.source].append(link)
            self.links_in[link.target].append(link)
            self.link_by_id[r.get("id") or f"{link.source}|{link.type}|{link.target}"] = link
        for r in _read_jsonl(d / "evidence.jsonl"):
            if r.get("item_id") and r.get("passage_id"):
                self.extra_evidence[r["item_id"]].append(
                    {k: r.get(k) for k in ("passage_id", "start", "end", "quote", "supports")}
                )
        for r in _read_jsonl(d / "measurements.jsonl"):
            try:
                value = float(r["value"]) if r.get("value") is not None else None
            except (TypeError, ValueError):
                value = None
            self.measures.append(Measurement(
                id=r["id"],
                metric_id=r["metric_id"],
                subject_id=r.get("subject_id") or "",
                period=str(r.get("period") or ""),
                value=value,
                unit=r.get("unit") or "",
                reported_in_id=r.get("reported_in_id") or "",
                printed_value=r.get("printed_value"),
                basis=r.get("basis"),
                scale=r.get("scale"),
                own_year=r.get("own_year"),
                source_passage_id=r.get("source_passage_id"),
                restates_id=r.get("restates_id"),
            ))
        emb = d / "passage_embeddings.jsonl"
        if not emb.exists():
            emb = d / "embeddings.jsonl"
        for r in _read_jsonl(emb):
            if r.get("passage_id") and isinstance(r.get("embedding"), list):
                self.embeddings[r["passage_id"]] = [float(x) for x in r["embedding"]]
        for pid, p in self.passages.items():
            tf = Counter(tokens(f"{p.section_heading or ''} {p.text}"))
            self._tf[pid] = tf
            self._df.update(tf.keys())
        logger.info(
            "[jsonl_store] loaded from %s: documents=%d passages=%d excerpts=%d summaries=%d "
            "entities=%d links=%d measurements=%d embeddings=%d",
            d, len(self.documents), len(self.passages), len(self.excerpts), len(self.summaries),
            len(self.entities), len(self.link_by_id), len(self.measures), len(self.embeddings),
        )

    # GraphStore ----------------------------------------------------------------------------

    async def health(self) -> Dict[str, Any]:
        return {
            "backend": self.name,
            "ok": bool(self.passages),
            "documents": len(self.documents),
            "passages": len(self.passages),
            "entities": len(self.entities),
        }

    async def get_document(self, document_id: str) -> Optional[Document]:
        return self.documents.get(document_id)

    async def get_passage(self, passage_id: str) -> Optional[Passage]:
        return self.passages.get(passage_id)

    async def passages_in_document(self, document_id: str) -> List[Passage]:
        return [self.passages[pid] for pid in self.by_document.get(document_id, [])]

    async def excerpt_for(self, passage_id: str) -> Optional[Excerpt]:
        return self.excerpts.get(passage_id)

    async def summary_for(self, passage_id: str) -> Optional[str]:
        return self.summaries.get(passage_id)

    def _year_ok(self, pid: str, year_from: Optional[int], year_to: Optional[int]) -> bool:
        if year_from is None and year_to is None:
            return True
        doc = self.documents.get(self.passages[pid].document_id)
        year = doc.report_year if doc else None
        if year is None:
            return False
        return (year_from is None or year >= year_from) and (year_to is None or year <= year_to)

    async def search_passages(
        self,
        query: str,
        *,
        embedding: Optional[Sequence[float]] = None,
        limit: int = 5,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        document_id: Optional[str] = None,
        **_: Any,
    ) -> List[Tuple[str, float]]:
        q = tokens(query)
        n = max(1, len(self.passages))
        scores: Dict[str, float] = {}
        for pid, tf in self._tf.items():
            if not self._year_ok(pid, year_from, year_to):
                continue
            if document_id and self.passages[pid].document_id != document_id:
                continue
            s = 0.0
            for t in q:
                if t in tf:
                    idf = math.log(1 + n / (1 + self._df[t]))
                    s += idf * (1 + math.log(tf[t]))
            if s:
                scores[pid] = s
        if scores:
            top = max(scores.values())
            scores = {k: v / top for k, v in scores.items()}
        if embedding is not None:
            for pid, vec in self.embeddings.items():
                if pid in self.passages and self._year_ok(pid, year_from, year_to) and (
                        not document_id or self.passages[pid].document_id == document_id):
                    c = _cosine(embedding, vec)
                    if c > 0:
                        scores[pid] = scores.get(pid, 0.0) * 0.4 + c * 0.6
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        return ranked[: max(1, limit)]

    async def find_exact(self, phrase: str, *, limit: int = 10) -> List[Tuple[str, int, int]]:
        out = []
        for pid, p in self.passages.items():
            for start, end in find_normalized(phrase, p.text):
                out.append((pid, start, end))
                if len(out) >= limit:
                    return out
        return out

    async def get_entity(self, entity_id: str) -> Optional[Entity]:
        return self.entities.get(entity_id)

    async def find_entities(self, query: str, *, types: Sequence[str] = (), limit: int = 5,
                            embedding: Optional[Sequence[float]] = None, **_: Any) -> List[Entity]:
        ql = (query or "").strip().lower()
        if not ql:
            return []
        if ql in (e.lower() for e in self.entities):
            ent = self.entities.get(query) or next(e for k, e in self.entities.items() if k.lower() == ql)
            return [ent] if not types or ent.type in types else []
        q = set(tokens(query))
        scored = []
        for ent in self.entities.values():
            if types and ent.type not in types:
                continue
            names = [ent.label, *ent.aliases]
            for key in ("exact_words", "name", "exact_form", "statement", "title"):
                if isinstance(ent.fields.get(key), str):
                    names.append(ent.fields[key])
            score = 0.0
            for name in names:
                nl = name.lower()
                if nl == ql:
                    score = max(score, 3.0)
                elif ql in nl or (len(nl) > 3 and nl in ql):
                    score = max(score, 2.0)
            hay = set(tokens(" ".join(names) + " " + ent.description))
            if q:
                score += len(q & hay) / len(q)
            if score > 0.34:
                scored.append((score, ent))
        scored.sort(key=lambda se: (-se[0], se[1].id))
        return [e for _, e in scored[:limit]]

    async def measured_metrics(self, subject_id: str) -> List[Dict[str, Any]]:
        return []

    async def links(
        self, entity_id: str, *, types: Sequence[str] = (), direction: str = "both", limit: int = 50
    ) -> List[Link]:
        out: List[Link] = []
        if direction in ("out", "both"):
            out += self.links_out.get(entity_id, [])
        if direction in ("in", "both"):
            out += self.links_in.get(entity_id, [])
        if types:
            out = [l for l in out if l.type in types]
        return out[:limit]

    async def evidence_for(self, item_id: str) -> List[Dict[str, Any]]:
        refs: List[Dict[str, Any]] = []
        ent = self.entities.get(item_id)
        if ent:
            refs += ent.evidence_refs
        link = self.link_by_id.get(item_id)
        if link:
            refs += link.evidence_refs
        refs += self.extra_evidence.get(item_id, [])
        return refs

    async def measurements(
        self,
        metric_id: str,
        *,
        subject_id: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[Measurement]:
        out = []
        for m in self.measures:
            if m.metric_id != metric_id:
                continue
            if subject_id and m.subject_id != subject_id:
                continue
            year = _int_or_none(str(m.period)[:4])
            if year_from is not None and (year is None or year < year_from):
                continue
            if year_to is not None and (year is None or year > year_to):
                continue
            out.append(m)
        return out
