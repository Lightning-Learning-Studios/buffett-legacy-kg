# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Graph backend for the production graph database (spec 8.1, D7).

The graph shape is the one ``a private Lightning folder``'s loader writes
(``python -m oracle_kg.load neo4j``; a private Lightning folder). In short:

* Every node has the label of its type plus the shared label ``Buffett``, and the
  properties ``id``, ``build_id`` and ``load_id``. Only one load lives in the database: the
  loader deletes everything an earlier load wrote once a new load succeeds (spec 17.4.11),
  so the service does not filter by build. Set ``BUFFETT_BUILD_ID`` to pin one build anyway.
* ``Document``: kind, title, report_year, official_url, source_format (pdf or html), served.
* ``Passage``: document_id, ord, text, section_heading, page_number, paragraph_number, part,
  author, char_start, char_end, embedding, and the public layer excerpt_text,
  excerpt_start, excerpt_end, excerpt_url and summary.
* Meaning-layer nodes: label, description, aliases, origin, report_year, status, the
  type's own fields (nested values are JSON strings named ``<field>_json``),
  ``provenance_json``, and ``private_json``: the originals of fields the loader's copy check
  blanked. ``label``, ``description`` and the fields are the public-safe copies.
* Node evidence: ``(item)-[:EVIDENCED_BY {id, start, end, quote, ord}]->(Passage)``.
* Links: the ontology's relationship types, with id, origin, reason, report_year, status,
  ``qualifiers_json``, ``private_json`` and ``evidence_json`` (a JSON list of
  {passage_id, start, end, quote}).
* ``Metric`` nodes (id ``metric:<name>``, label, description, unit, definition_text) and
  ``Measurement`` nodes (metric_id, subject_id, period, value, unit, scale, basis,
  reported_in_id, printed_value, own_year, source_passage_id, restates_id).
* Indexes: vector ``buffett_passage_vec`` on Passage.embedding, full text
  ``buffett_passage_text`` on Passage.text, unique ``id`` on ``Buffett`` and on every label.
  Retrieval layer (oracle_kg/load/indexes.py): vector ``buffett_summary_vec`` on
  Passage.summary_embedding, vector ``buffett_item_vec`` on every item's ``item_embedding``,
  full text ``buffett_item_text`` on items' ``search_names`` and ``description``.

Search is hybrid: vector and full-text channels fused by reciprocal rank fusion, plus graph
hops from the best-matching items to their evidence (graph/retrieval.py). Each channel degrades
to nothing when its index is missing, so an older load still answers by keywords and names.

This store returns full passage text and the private originals. What leaves the service
is decided in ``graph.view.GuideData`` by the turn's access mode.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from buffett.textnorm import find_normalized

from .base import Document, Entity, Excerpt, Link, Measurement, Passage
from .jsonl_store import tokens
from .retrieval import HOP2_TYPES, Params, fuse, hop_scores, jev_scores, rerank_order, rerank_scores, rrf

logger = logging.getLogger(__name__)

_YEAR = re.compile(r"\b(19[5-9]\d|20[0-3]\d)\b")
_LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
_PASSAGE_FIELDS = (
    "p.id AS id, p.document_id AS document_id, p.ord AS ord, p.text AS text, "
    "p.section_heading AS section_heading, p.page_number AS page_number, "
    "p.paragraph_number AS paragraph_number, p.author AS author, p.part AS part, "
    "p.char_start AS char_start, p.char_end AS char_end"
)
_ENTITY_SKIP = {"id", "label", "description", "aliases", "origin", "report_year", "evidence_json",
                "build_id", "load_id", "embedding", "provenance_json", "private_json", "type", "status",
                "featured_rank", "item_embedding", "summary_embedding", "search_names", "embedding_text_hash"}
# Node properties without the vectors (1,024 numbers each never need to cross the network).
_PROPS = "{.*, embedding: null, item_embedding: null, summary_embedding: null}"
_STOP = {"what", "which", "who", "whom", "how", "why", "when", "where", "does", "did", "the", "and", "for", "with",
         "about", "his", "her", "its", "that", "this", "there", "their", "they", "was", "were", "are", "is", "has",
         "have", "had", "buffett", "buffett's", "warren", "say", "says", "said", "think", "thought", "mean", "means",
         "explain", "tell", "should", "would", "could", "can", "from", "into", "over", "than", "then", "them", "you",
         "your", "our", "letters", "letter", "plain", "words", "view", "views", "describe", "describes", "write",
         "wrote", "written", "an", "of", "to", "in", "on", "a", "it", "be", "by", "as", "or", "do", "i", "me", "my"}
# Labels that are not meaning-layer items: find_entities never returns them.
_NOT_ENTITIES = ("Passage", "Document", "Sentence", "Measurement")
_EVIDENCE_LIMIT = 50
# Passages and documents do not change within one load (passage ids hash their text), so they
# are cached for a while. A new load is picked up when an entry expires.
_CACHE_TTL_S = float(os.getenv("BUFFETT_GRAPH_CACHE_SECONDS", "600"))
_CACHE_MAX = 4000


_Q_LEAD = re.compile(
    r"^(?:what(?:'s| is| are| was| were| does| do| did)?|who (?:said|wrote)|explain|define|describe|tell me about|"
    r"how does (?:buffett|he) (?:define|explain|describe|use))\s+", re.I)
_Q_TRAIL = re.compile(r"\s+(?:mean|means|stand for|refer to)(?:\s+in the letters)?$|\s+in the letters$", re.I)
_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.I)


def core_term(query: str) -> str:
    """The term a question asks about, lower case: "What is a moat?" gives "moat"; a bare term is
    returned as it is. Empty when nothing is left."""
    t = (query or "").strip().strip("?!. ").strip("'\"‘’“” ")
    t = _Q_LEAD.sub("", t)
    t = _Q_TRAIL.sub("", t)
    t = _ARTICLE.sub("", t)
    return t.strip("'\"‘’“” ").lower()


def _json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _passage(r: Dict[str, Any]) -> Passage:
    return Passage(
        id=r["id"], document_id=r["document_id"], order=int(r.get("ord") or 0), text=r.get("text") or "",
        section_heading=r.get("section_heading"), page_start=r.get("page_number"), page_end=r.get("page_number"),
        para_start=r.get("paragraph_number"), para_end=r.get("paragraph_number"), author=r.get("author"),
        part=r.get("part") or "body", start=r.get("char_start"), end=r.get("char_end"),
    )


def _entity(props: Dict[str, Any], labels: Sequence[str], evidence: Optional[List[Dict[str, Any]]] = None) -> Entity:
    etype = next((l for l in labels if l != "Buffett"), props.get("type") or "")
    fields: Dict[str, Any] = {}
    for k, v in props.items():
        if k in _ENTITY_SKIP:
            continue
        if k.endswith("_json"):
            fields[k[:-5]] = _json(v, v)
        else:
            fields[k] = v
    refs = [e for e in (evidence or []) if e and e.get("passage_id")]
    if not refs:
        refs = _json(props.get("evidence_json"), [])
    return Entity(
        id=props["id"], type=etype, label=props.get("label") or props["id"],
        description=props.get("description") or "", aliases=list(props.get("aliases") or []),
        origin=props.get("origin") or "stated", evidence_refs=refs,
        report_year=props.get("report_year"), fields=fields, private=_json(props.get("private_json"), {}),
    )


def _link(rtype: str, source: str, target: str, props: Dict[str, Any]) -> Link:
    return Link(
        type=rtype, source=source, target=target, origin=props.get("origin") or "stated",
        evidence_refs=_json(props.get("evidence_json"), []), reason=props.get("reason"),
        qualifiers=_json(props.get("qualifiers_json"), {}), report_year=props.get("report_year"),
        id=props.get("id"), private=_json(props.get("private_json"), {}),
    )


# Node evidence, newest load only, in the loader's order.
_NODE_EVIDENCE = (
    " OPTIONAL MATCH (n)-[e:EVIDENCED_BY]->(ep:Passage)"
    " WITH n, e, ep ORDER BY e.ord"
    " WITH n, [x IN collect(CASE WHEN e IS NULL THEN null ELSE"
    " {passage_id: ep.id, start: e.start, end: e.end, quote: e.quote} END) WHERE x IS NOT NULL]"
    f"[0..{_EVIDENCE_LIMIT}] AS evidence"
)


class Neo4jStore:
    name = "neo4j"

    def __init__(self, driver: Any = None, database: Optional[str] = None) -> None:
        self.database = database or os.getenv("NEO4J_DATABASE") or "neo4j"
        self.build_id = os.getenv("BUFFETT_BUILD_ID") or None
        self._cache: Dict[str, Tuple[float, Any]] = {}
        if driver is not None:  # tests and scripts pass their own
            self.driver = driver
            return
        from neo4j import AsyncGraphDatabase

        uri = os.environ["NEO4J_URI"]
        user = os.getenv("NEO4J_USER") or os.getenv("NEO4J_USERNAME") or "neo4j"
        password = os.getenv("NEO4J_PASSWORD")
        if not password:
            raise ValueError("NEO4J_PASSWORD must be set for the neo4j backend")
        self.driver = AsyncGraphDatabase.driver(
            uri, auth=(user, password), max_connection_lifetime=200,
            max_connection_pool_size=10, connection_acquisition_timeout=5,
        )

    async def close(self) -> None:
        await self.driver.close()

    def _cached(self, key: str) -> Tuple[bool, Any]:
        hit = self._cache.get(key)
        if hit is not None and hit[0] > time.monotonic():
            return True, hit[1]
        return False, None

    def _remember(self, key: str, value: Any) -> Any:
        if len(self._cache) >= _CACHE_MAX:
            self._cache.clear()
        self._cache[key] = (time.monotonic() + _CACHE_TTL_S, value)
        return value

    async def _passage_bundle(self, passage_id: str) -> Optional[Dict[str, Any]]:
        """One round trip for a passage, its excerpt and its summary, cached."""
        found, value = self._cached("p:" + passage_id)
        if found:
            return value
        rows = await self._q(
            "MATCH (p:Passage:Buffett {id: $id}) WHERE true" + self._build("p")
            + f" RETURN {_PASSAGE_FIELDS}, coalesce(p.served, true) AS served, p.excerpt_text AS x_text,"
            " p.excerpt_start AS x_start, p.excerpt_end AS x_end, p.excerpt_url AS x_url, p.summary AS summary LIMIT 1",
            id=passage_id,
        )
        return self._remember("p:" + passage_id, rows[0] if rows else None)

    def _build(self, var: str) -> str:
        return f" AND {var}.build_id = $build_id" if self.build_id else ""

    async def _q(self, cypher: str, **params: Any) -> List[Dict[str, Any]]:
        params.setdefault("build_id", self.build_id)
        async with self.driver.session(database=self.database) as session:
            result = await session.run(cypher, params)
            return [r.data() async for r in result]

    async def health(self) -> Dict[str, Any]:
        try:
            rows = await self._q("MATCH (p:Passage:Buffett) RETURN count(p) AS n")
            return {"backend": self.name, "ok": True, "passages": rows[0]["n"] if rows else 0}
        except Exception as exc:  # health never raises
            return {"backend": self.name, "ok": False, "error": type(exc).__name__}

    async def get_document(self, document_id: str) -> Optional[Document]:
        found, value = self._cached("d:" + document_id)
        if found:
            return value
        return self._remember("d:" + document_id, await self._get_document(document_id))

    async def _get_document(self, document_id: str) -> Optional[Document]:
        rows = await self._q(
            "MATCH (d:Document:Buffett {id: $id}) WHERE true" + self._build("d") + " RETURN properties(d) AS d LIMIT 1",
            id=document_id,
        )
        if not rows:
            return None
        d = rows[0]["d"]
        fmt = (d.get("source_format") or d.get("format") or "html").lower()
        return Document(
            id=d["id"], title=d.get("title") or d["id"], kind=d.get("kind") or "annual_letter",
            report_year=d.get("report_year"), url=d.get("official_url") or d.get("url"),
            source_format="pdf" if fmt == "pdf" else "html",
            served=bool(d.get("served", d.get("kind") != "partnership_letter")),
        )

    async def get_passage(self, passage_id: str) -> Optional[Passage]:
        r = await self._passage_bundle(passage_id)
        return _passage(r) if r and r.get("served", True) else None

    async def passages_in_document(self, document_id: str) -> List[Passage]:
        rows = await self._q(
            "MATCH (p:Passage:Buffett {document_id: $doc}) WHERE coalesce(p.served, true)" + self._build("p")
            + f" RETURN {_PASSAGE_FIELDS} ORDER BY p.ord",
            doc=document_id,
        )
        return [_passage(r) for r in rows]

    async def excerpt_for(self, passage_id: str) -> Optional[Excerpt]:
        r = await self._passage_bundle(passage_id)
        if not r or not r.get("x_text"):
            return None
        return Excerpt(passage_id=passage_id, text=r["x_text"], start=r.get("x_start"), end=r.get("x_end"),
                       source_url=r.get("x_url"))

    async def summary_for(self, passage_id: str) -> Optional[str]:
        r = await self._passage_bundle(passage_id)
        return (r or {}).get("summary") or None

    async def _channel(self, cypher: str, **params: Any) -> List[Dict[str, Any]]:
        """One search channel. A missing index (an older load) gives an empty list, never an error."""
        try:
            return await self._q(cypher, **params)
        except Exception as exc:  # noqa: BLE001 - a channel must never fail the search
            logger.info("[search] channel skipped: %s", type(exc).__name__)
            return []

    @staticmethod
    def _keywords(query: str) -> List[str]:
        words = [w for w in re.findall(r"[\w']+", query or "") if len(w) > 2 and w.lower() not in _STOP]
        return list(dict.fromkeys(words))[:12]

    @staticmethod
    def _lucene_terms(words: Sequence[str]) -> List[str]:
        # lower case, so a word such as "AND" or "NOT" is never read as an operator
        return [_LUCENE_SPECIAL.sub(r"\\\1", w.lower()) for w in words]

    async def search_passages(
        self,
        query: str,
        *,
        embedding: Optional[Sequence[float]] = None,
        limit: int = 5,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        document_id: Optional[str] = None,
        params: Optional[Params] = None,
        trace: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[str, float]]:
        """Passage ids with a fused score, best first. ``trace`` (optional dict) receives each
        channel's ranked ids, for the evaluation harness."""
        P = params or Params.from_env()
        filtered = year_from is not None or year_to is not None or document_id is not None
        k = max(limit * 4, P.candidates) * (3 if filtered else 1)
        where = (
            " MATCH (d:Document:Buffett {id: p.document_id}) WHERE coalesce(p.served, true)"
            " AND ($yf IS NULL OR d.report_year >= $yf) AND ($yt IS NULL OR d.report_year <= $yt)"
            " AND ($doc IS NULL OR p.document_id = $doc)"
        )
        f = {"yf": year_from, "yt": year_to, "doc": document_id}
        words = self._keywords(query)

        async def vec(index: str, kk: int = k, ff: Optional[Dict[str, Any]] = None) -> List[Tuple[str, float]]:
            if embedding is None:
                return []
            rows = await self._channel(
                f"CALL db.index.vector.queryNodes('{index}', $k, $vec) YIELD node AS p, score"
                + where + " RETURN p.id AS id, score ORDER BY score DESC", k=kk, vec=list(embedding), **(ff or f))
            return [(r["id"], float(r["score"])) for r in rows]

        async def named_years() -> List[Tuple[str, float]]:
            """A question that names a letter's year ("the 1994 letter") ranks that letter's passages."""
            years = [int(y) for y in dict.fromkeys(_YEAR.findall(query or ""))][:3]
            if not years or P.w_year <= 0 or filtered:
                return []
            out: List[Tuple[str, float]] = []
            for y in years:
                out += (await vec("buffett_passage_vec", 400, {"yf": y, "yt": y, "doc": None}))[:10]
            return sorted(out, key=lambda t: -t[1])

        async def items() -> List[Tuple[str, float]]:
            if P.hop_depth <= 0 and not P.alias_expansion:
                return []
            return await self._item_ids(query, embedding=embedding, types=(), limit=P.hop_seeds, params=P)

        passage_vec, summary_vec, seeds, year_vec = await asyncio.gather(
            vec("buffett_passage_vec"), vec("buffett_summary_vec"), items(), named_years())

        extra: List[str] = []
        if P.alias_expansion and seeds:
            extra = await self._aliases_of([i for i, _ in seeds[:3]], words)

        async def text() -> List[Tuple[str, float]]:
            terms = self._lucene_terms(words) + ['"' + _LUCENE_SPECIAL.sub(r"\\\1", a) + '"' for a in extra]
            if not terms:
                return []
            rows = await self._channel(
                "CALL db.index.fulltext.queryNodes('buffett_passage_text', $q, {limit: $k}) YIELD node AS p, score"
                + where + " RETURN p.id AS id, score ORDER BY score DESC", q=" OR ".join(terms), k=k, **f)
            return [(r["id"], float(r["score"])) for r in rows]

        async def graph() -> List[Tuple[str, float]]:
            if P.hop_depth <= 0 or not seeds:
                return []
            return await self._hop_passages(seeds, P, where, f, embedding=embedding, trace=trace)

        passage_text, hop = await asyncio.gather(text(), graph())
        channels = {"passage_vec": (P.w_passage_vec, passage_vec), "summary_vec": (P.w_summary_vec, summary_vec),
                    "passage_text": (P.w_passage_text, passage_text), "graph": (P.w_graph, hop),
                    "named_year": (P.w_year, year_vec)}
        fused = fuse(list(channels.values()), P)
        if P.rerank and fused:
            fused = await self._rerank(query, fused, P)
        if trace is not None:
            trace.update({name: [i for i, _ in lst] for name, (_, lst) in channels.items()})
            trace["scored"] = {name: lst for name, (_, lst) in channels.items()}
            trace.update({"seeds": [i for i, _ in seeds], "alias_terms": len(extra)})
        return fused[:limit]

    async def _rerank(self, query: str, fused: List[Tuple[str, float]], P: Params) -> List[Tuple[str, float]]:
        """Reorder the top ``rerank_top`` passages with a cross-encoder (DeepInfra). Any failure
        keeps the fused order."""
        top = fused[: P.rerank_top]
        texts = {}
        for pid, _ in top:
            b = await self._passage_bundle(pid)
            texts[pid] = ((b or {}).get("text") or "")[:2000]
        if P.rerank_with == "jev":
            scores = await jev_scores(query, [texts[pid] for pid, _ in top])
        else:
            scores = await rerank_scores(query, [texts[pid] for pid, _ in top])
        if scores is None:
            return fused
        return rerank_order(top, scores, P.rerank_blend) + fused[P.rerank_top:]

    async def _aliases_of(self, ids: Sequence[str], words: Sequence[str]) -> List[str]:
        """Names of the given items that the query did not already contain (alias expansion)."""
        rows = await self._channel(
            "MATCH (n:Buffett) WHERE n.id IN $ids RETURN n.label AS label, coalesce(n.aliases, []) AS aliases", ids=list(ids))
        have = {w.lower() for w in words}
        out: List[str] = []
        for r in rows:
            for name in [r.get("label") or ""] + list(r.get("aliases") or []):
                name = name.strip()
                if 3 <= len(name) <= 60 and name.lower() not in have and len(name.split()) <= 5:
                    out.append(name)
        return list(dict.fromkeys(out))[:6]

    async def _hop_passages(self, seeds: Sequence[Tuple[str, float]], P: Params, where: str,
                            f: Dict[str, Any], embedding: Optional[Sequence[float]] = None,
                            trace: Optional[Dict[str, Any]] = None) -> List[Tuple[str, float]]:
        """Graph hops: seed items, then their evidence passages (1 step) and, with depth 2, the
        evidence of items one typed link away (2 steps).

        A passage reached in ``n`` steps scores ``seed score * hop_decay ** (n - 1)``. With
        ``hop_sim`` 1 that score is multiplied by the passage's cosine similarity to the query, so
        an idea with 50 evidence passages ranks the ones that speak to the question first instead
        of tying them all at the seed's score (the final graph has many such ideas)."""
        seed_rows = [{"id": i, "score": float(sc)} for i, sc in seeds]
        vec = list(embedding) if embedding is not None else None
        sim = ("CASE WHEN $vec IS NULL OR p.embedding IS NULL THEN 1.0"
               " ELSE vector.similarity.cosine(p.embedding, $vec) END")
        rows = await self._channel(
            "UNWIND $seeds AS s MATCH (n:Buffett {id: s.id})-[e:EVIDENCED_BY|OCCURS_IN]->(p:Passage)"
            + where + f" RETURN p.id AS id, max(s.score) AS score, {sim} AS sim",
            seeds=seed_rows, vec=vec, **f)
        raw: Dict[str, List[float]] = {r["id"]: [float(r["score"]), 0.0, float(r["sim"])] for r in rows}
        if P.hop_depth >= 2:
            rows = await self._channel(
                "UNWIND $seeds AS s MATCH (n:Buffett {id: s.id})-[r]-(m:Buffett) WHERE type(r) IN $types"
                " AND NOT m:Passage AND NOT m:Document"
                " WITH s, m LIMIT 200 MATCH (m)-[:EVIDENCED_BY]->(p:Passage)"
                + where + f" RETURN p.id AS id, max(s.score) AS score, {sim} AS sim",
                seeds=seed_rows, types=list(HOP2_TYPES), vec=vec, **f)
            for r in rows:
                slot = raw.setdefault(r["id"], [0.0, 0.0, float(r["sim"])])
                slot[1] = max(slot[1], float(r["score"]))
        if trace is not None:
            trace["graph_raw"] = [[pid, round(a, 5), round(b, 5), round(c, 5)] for pid, (a, b, c) in raw.items()]
        return hop_scores(raw, P)

    async def ranked_evidence(self, item_id: str, *, embedding: Optional[Sequence[float]] = None,
                              limit: int = 3) -> List[Dict[str, Any]]:
        """An item's evidence, one ref per passage, best first.

        The graph stores evidence in the loader's order, which is letter order: the first refs are
        the earliest letters, not the best ones. Here a passage ranks by its cosine similarity to
        the query (when there is one) plus a small bonus per evidence span the item has in it (a
        passage that states the idea several times is usually the one that explains it). The ref
        keeps the longest span, which is usually the full statement rather than a fragment."""
        vec = list(embedding) if embedding is not None else None
        rows = await self._channel(
            "MATCH (n:Buffett {id: $id})-[e:EVIDENCED_BY]->(p:Passage) WHERE coalesce(p.served, true)" + self._build("n")
            + " WITH p, collect({start: e.start, end: e.end, quote: e.quote, ord: e.ord}) AS spans"
            " RETURN p.id AS passage_id, p.document_id AS document_id, spans,"
            " CASE WHEN $vec IS NULL OR p.embedding IS NULL THEN 0.0"
            " ELSE vector.similarity.cosine(p.embedding, $vec) END AS sim",
            id=item_id, vec=vec)
        ranked = []
        for r in rows:
            spans = r.get("spans") or []
            first = min((s.get("ord") or 0) for s in spans) if spans else 0
            best = max(spans, key=lambda s: ((s.get("end") or 0) - (s.get("start") or 0)), default={})
            score = float(r.get("sim") or 0.0) + 0.02 * min(len(spans), 5)
            ranked.append((-score, first, {"passage_id": r["passage_id"], "document_id": r.get("document_id"),
                                           "start": best.get("start"),
                                           "end": best.get("end"), "quote": best.get("quote"),
                                           "score": round(score, 4)}))
        ranked.sort(key=lambda t: (t[0], t[1]))
        return [ref for _, _, ref in ranked[:limit]]

    async def walk_passages(self, query: str, *, embedding: Optional[Sequence[float]], types: Sequence[str],
                            items: int = 16, limit: int = 8) -> List[Dict[str, Any]]:
        """Graph walk (round 3): the items that best match the query (hybrid item search), then the
        passages that evidence them, ranked by closeness to the query, with a small bonus per evidence
        span. Each row names the matched items the passage evidences, best item first."""
        ranked = await self._item_ids(query, embedding=embedding, types=types, limit=items)
        ids = [i for i, _ in ranked][:items]
        if not ids:
            return []
        order = {i: r for r, i in enumerate(ids)}
        vec = list(embedding) if embedding is not None else None
        rows = await self._channel(
            "MATCH (n:Buffett)-[e:EVIDENCED_BY]->(p:Passage) WHERE n.id IN $ids AND coalesce(p.served, true)"
            + self._build("n") +
            " WITH p, collect(DISTINCT n.id) AS items, count(e) AS spans"
            " RETURN p.id AS passage_id, items, spans,"
            " CASE WHEN $vec IS NULL OR p.embedding IS NULL THEN 0.0"
            " ELSE vector.similarity.cosine(p.embedding, $vec) END AS sim",
            ids=ids, vec=vec)
        out = []
        for r in rows:
            its = sorted(r.get("items") or [], key=lambda i: order.get(i, 99))
            score = float(r.get("sim") or 0.0) + 0.01 * min(int(r.get("spans") or 0), 5)
            if vec is None:  # no vector: the best matched item decides
                score = 1.0 / (1 + order.get(its[0], 99)) if its else 0.0
            out.append({"passage_id": r["passage_id"], "items": its, "score": round(score, 4)})
        out.sort(key=lambda x: (-x["score"], x["passage_id"]))
        P = Params.from_env()
        if P.rerank and out:
            # Round 3: the same optional rerank as find_passages (BUFFETT_RET_RERANK), on the walk's top passages.
            by_id = {r["passage_id"]: r for r in out}
            order = await self._rerank(query, [(r["passage_id"], r["score"]) for r in out], P)
            out = [by_id[pid] for pid, _ in order if pid in by_id]
        return out[:limit]

    async def find_exact(self, phrase: str, *, limit: int = 10) -> List[Tuple[str, int, int]]:
        words = [w for w in re.findall(r"[\w']+", phrase or "")][:12]
        if not words:
            return []
        lucene = '"' + " ".join(_LUCENE_SPECIAL.sub(r"\\\1", w) for w in words) + '"'
        rows = await self._q(
            "CALL db.index.fulltext.queryNodes('buffett_passage_text', $q, {limit: 25}) YIELD node AS p "
            "WHERE coalesce(p.served, true)" + self._build("p") + " RETURN p.id AS id, p.text AS text",
            q=lucene,
        )
        out = []
        for r in rows:
            for start, end in find_normalized(phrase, r.get("text") or ""):
                out.append((r["id"], start, end))
                if len(out) >= limit:
                    return out
        return out

    async def get_entity(self, entity_id: str) -> Optional[Entity]:
        found, value = self._cached("e:" + entity_id)
        if found:
            return value
        return self._remember("e:" + entity_id, await self._get_entity(entity_id))

    async def _get_entity(self, entity_id: str) -> Optional[Entity]:
        rows = await self._q(
            "MATCH (n:Buffett {id: $id}) WHERE NOT n:Passage AND NOT n:Document" + self._build("n")
            + _NODE_EVIDENCE + f" RETURN n {_PROPS} AS props, labels(n) AS labels, evidence LIMIT 1",
            id=entity_id,
        )
        return _entity(rows[0]["props"], rows[0]["labels"], rows[0].get("evidence")) if rows else None

    async def _name_match(self, query: str, *, types: Sequence[str] = (), limit: int = 5) -> List[Dict[str, Any]]:
        """Name matches first (exact 3, contained 2), then the share of the query's words found in
        the label, aliases, exact words or description (the JSONL backend's rule: at least a third)."""
        words = sorted(set(tokens(query or "")))[:16]
        rows = await self._q(
            "MATCH (n:Buffett) WHERE NOT any(l IN labels(n) WHERE l IN $skip)"
            " AND ($types = [] OR any(l IN labels(n) WHERE l IN $types))" + self._build("n") +
            " WITH n, toLower($q) AS q, [x IN coalesce(n.aliases, []) | toLower(x)] AS al"
            " WITH n, q, al, toLower(coalesce(n.label, '') + ' ' + coalesce(n.exact_words, '') + ' '"
            " + coalesce(n.description, '') + ' ' + reduce(acc = '', a IN al | acc + ' ' + a)) AS hay"
            " WITH n, CASE WHEN n.id = $q OR toLower(n.label) = q OR q IN al"
            " OR ($core <> '' AND (toLower(n.label) = $core OR $core IN al)) THEN 3.0"
            " WHEN q <> '' AND (toLower(n.label) CONTAINS q OR any(a IN al WHERE a CONTAINS q)"
            " OR toLower(coalesce(n.exact_words, '')) CONTAINS q) THEN 2.0 ELSE 0.0 END"
            " + CASE WHEN size($words) = 0 THEN 0.0"
            " ELSE toFloat(size([w IN $words WHERE hay CONTAINS w])) / size($words) END AS score"
            f" WHERE score > 0.34 RETURN n {_PROPS} AS props, labels(n) AS labels, score"
            " ORDER BY score DESC, n.id LIMIT $limit",
            q=(query or "").strip(), words=words, types=list(types), limit=limit, skip=list(_NOT_ENTITIES),
            # the term inside a question ("What does margin of safety mean?" gives "margin of safety"):
            # an exact name match on it counts as an exact match on the query
            core=core_term(query),
        )
        return rows

    async def _item_ids(self, query: str, *, embedding: Optional[Sequence[float]], types: Sequence[str], limit: int,
                        params: Optional[Params] = None, trace: Optional[Dict[str, Any]] = None) -> List[Tuple[str, float]]:
        """Hybrid item search: name match, item vectors and item full text, fused by RRF."""
        P = params or Params.from_env()
        k = max(limit * 4, P.candidates)
        type_list = list(types)

        async def names() -> List[str]:
            rows = await self._name_match(query, types=types, limit=k)
            # exact and contained name matches (score >= 2) go first whatever the other channels say
            return [r["props"]["id"] for r in rows]

        async def vec() -> List[str]:
            if embedding is None:
                return []
            rows = await self._channel(
                "CALL db.index.vector.queryNodes('buffett_item_vec', $k, $vec) YIELD node AS n, score"
                " WHERE score >= $floor AND ($types = [] OR any(l IN labels(n) WHERE l IN $types))"
                + self._build("n") + " RETURN n.id AS id ORDER BY score DESC",
                k=k * (4 if type_list else 1), vec=list(embedding), types=type_list, floor=P.min_item_vec)
            return [r["id"] for r in rows]

        async def text() -> List[str]:
            words = self._keywords(query)
            if not words:
                return []
            terms = self._lucene_terms(words)
            q = "search_names:(" + " OR ".join(terms) + ")^3 OR description:(" + " OR ".join(terms) + ")"
            rows = await self._channel(
                "CALL db.index.fulltext.queryNodes('buffett_item_text', $q, {limit: $k}) YIELD node AS n, score"
                " WHERE ($types = [] OR any(l IN labels(n) WHERE l IN $types))" + self._build("n")
                + " RETURN n.id AS id ORDER BY score DESC",
                q=q, k=k * (4 if type_list else 1), types=type_list)
            return [r["id"] for r in rows]

        name_ids, vec_ids, text_ids = await asyncio.gather(names(), vec(), text())
        fused = rrf([(P.w_item_name, name_ids), (P.w_item_vec, vec_ids), (P.w_item_text, text_ids)], P.rrf_k)
        if trace is not None:
            trace.update({"item_name": name_ids[:10], "item_vec": vec_ids[:10], "item_text": text_ids[:10]})
        return fused[:limit]

    async def find_entities(self, query: str, *, types: Sequence[str] = (), limit: int = 5,
                            embedding: Optional[Sequence[float]] = None, params: Optional[Params] = None,
                            trace: Optional[Dict[str, Any]] = None) -> List[Entity]:
        """Items best first. Without an embedding and without the item indexes this is the name
        match alone (exact 3, contained 2, then the share of query words found)."""
        ranked = await self._item_ids(query, embedding=embedding, types=types, limit=limit, params=params, trace=trace)
        if not ranked:
            return []
        ids = [i for i, _ in ranked]
        rows = await self._q(
            "MATCH (n:Buffett) WHERE n.id IN $ids AND NOT n:Passage AND NOT n:Document" + self._build("n")
            + f" RETURN n {_PROPS} AS props, labels(n) AS labels", ids=ids)
        by_id = {r["props"]["id"]: r for r in rows}
        return [_entity(by_id[i]["props"], by_id[i]["labels"]) for i in ids if i in by_id]

    async def measured_metrics(self, subject_id: str) -> List[Dict[str, Any]]:
        """Which metrics have values for a company, with the years covered (who_or_what hop)."""
        rows = await self._channel(
            "MATCH (m:Measurement:Buffett {subject_id: $s})" + " WHERE true" + self._build("m")
            + " WITH m.metric_id AS metric_id, toInteger(substring(toString(m.period), 0, 4)) AS y"
            " RETURN metric_id, count(*) AS n, min(y) AS first, max(y) AS last ORDER BY n DESC LIMIT 10",
            s=subject_id)
        return rows

    async def links(
        self, entity_id: str, *, types: Sequence[str] = (), direction: str = "both", limit: int = 50
    ) -> List[Link]:
        pattern = {"out": "(a:Buffett {id: $id})-[r]->(b:Buffett)", "in": "(b:Buffett)-[r]->(a:Buffett {id: $id})"}.get(
            direction, "(a:Buffett {id: $id})-[r]-(b:Buffett)"
        )
        rows = await self._q(
            f"MATCH {pattern} WHERE type(r) <> 'EVIDENCED_BY' AND ($types = [] OR type(r) IN $types)"
            + self._build("r") +
            " RETURN type(r) AS type, startNode(r).id AS source, endNode(r).id AS target, properties(r) AS props"
            " ORDER BY r.report_year, r.id LIMIT $limit",
            id=entity_id, types=list(types), limit=limit,
        )
        return [_link(r["type"], r["source"], r["target"], r["props"] or {}) for r in rows]

    async def evidence_for(self, item_id: str) -> List[Dict[str, Any]]:
        ent = await self.get_entity(item_id)
        if ent is not None:
            return ent.evidence_refs
        rows = await self._q(
            "MATCH (:Buffett)-[r]->(:Buffett) WHERE r.id = $id AND type(r) <> 'EVIDENCED_BY'" + self._build("r")
            + " RETURN r.evidence_json AS ev LIMIT 1",
            id=item_id,
        )
        return _json(rows[0]["ev"], []) if rows else []

    async def measurements(
        self,
        metric_id: str,
        *,
        subject_id: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[Measurement]:
        rows = await self._q(
            "MATCH (m:Measurement:Buffett {metric_id: $metric}) WHERE ($subject IS NULL OR m.subject_id = $subject)"
            + self._build("m") +
            " WITH m, toInteger(substring(toString(m.period), 0, 4)) AS y"
            " WHERE ($yf IS NULL OR y >= $yf) AND ($yt IS NULL OR y <= $yt)"
            " RETURN properties(m) AS m ORDER BY m.period, m.reported_in_id",
            metric=metric_id, subject=subject_id, yf=year_from, yt=year_to,
        )
        out = []
        for r in rows:
            m = r["m"]
            out.append(Measurement(
                id=m["id"], metric_id=m["metric_id"], subject_id=m.get("subject_id") or "",
                period=str(m.get("period") or ""), value=m.get("value"), unit=m.get("unit") or "",
                reported_in_id=m.get("reported_in_id") or "", printed_value=m.get("printed_value"),
                basis=m.get("basis"), scale=m.get("scale"), own_year=m.get("own_year"),
                source_passage_id=m.get("source_passage_id"), restates_id=m.get("restates_id"),
            ))
        return out
