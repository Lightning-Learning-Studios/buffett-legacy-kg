"""The gateway's ten read-only tools, as plain async functions.

Each takes a store (the chat service's ``Neo4jStore``, or a fake in the tests) and the caller's
arguments, and returns a dict through ``view.finish``. Search is the chat service's hybrid search
(``find_entities`` and ``search_passages``); this module only decides what to ask for and how to
shape the answer. No tool takes free-form Cypher or SQL.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from . import config, public_index
from .backend import embed_query
from .view import View, finish

IDEA_TYPES = (
    "Concept", "Teaching", "Practice", "Claim", "Framework", "Theme", "Motif", "Dialectic", "Disposition", "Term",
    "Situation", "Question", "MoatType", "BusinessModelType", "EconomicProfile", "Case",
)
ALL_TYPES = IDEA_TYPES + ("Maxim", "Person", "Organization", "Principle")
TRACE_TYPES = ("Concept", "Teaching", "Theme", "Framework", "Dialectic", "Claim", "Practice", "Motif")
CHANGE_TYPES = ("REVISES", "QUALIFIES", "OUTCOME_OF", "REAFFIRMS", "RESTATES")
CHANGE_LABELS = {"REAFFIRMS": "repeated", "QUALIFIES": "qualified", "REVISES": "revised", "OUTCOME_OF": "outcome reported",
                 "RESTATES": "restated"}
ACTOR_LINKS = ("HELD_ROLE_AT", "HELD_STAKE_IN", "INVOLVES", "SUBSIDIARY_OF", "FAMILY_OF", "SUCCESSOR_OF", "INFLUENCED",
               "AUTHORED_BY", "ATTRIBUTED_TO", "PART_OF", "HAS_MOAT", "USES_MODEL")
LESSON_LINKS = ("EXEMPLIFIES", "GROUNDS", "ILLUMINATES", "APPLIES_TO")
DEFAULT_COMPANY = "organization:berkshire-hathaway"
_WORDS = re.compile(r"[a-z0-9]+")


def _index() -> public_index.PublicIndex:
    return public_index.get()


def _types(requested: list[str] | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not requested:
        return default
    bad = [t for t in requested if t not in ALL_TYPES]
    if bad:
        raise ValueError(f"unknown type {bad[0]!r}; use one of: {', '.join(ALL_TYPES)}")
    return tuple(requested)


async def _find(store: Any, query: str, types: tuple[str, ...], limit: int, embedding: Any = None) -> list[Any]:
    """Hybrid item search through the chat service's store, public items only. Asks for more than
    it needs, because the release leaves some items out."""
    found = await store.find_entities(query, types=types, limit=limit * 3, embedding=embedding)
    idx = _index()
    return [e for e in found if idx.item(e.id) is not None][:limit]


def _exact_name(idx: public_index.PublicIndex, name: str, types: tuple[str, ...]) -> str | None:
    """An item whose label, name or alias equals ``name`` (case ignored). Exact names beat search:
    "Berkshire Hathaway" must not resolve to one of its subsidiaries."""
    want = name.strip().lower()
    hits = []
    for item in idx.items.values():
        if item["type"] not in types:
            continue
        props = item.get("properties") or {}
        names = [item.get("label"), props.get("name"), *(props.get("aliases") or [])]
        if any(isinstance(n, str) and n.strip().lower() == want for n in names):
            hits.append((-(props.get("doc_count") or 0), item["id"]))
    return min(hits)[1] if hits else None


def _year_ok(year: Any, yf: int | None, yt: int | None) -> bool:
    if not isinstance(year, int):
        return yf is None and yt is None
    return not ((yf is not None and year < yf) or (yt is not None and year > yt))


# --- 1. search_ideas ---------------------------------------------------------------------------

async def search_ideas(store: Any, query: str, types: list[str] | None = None, limit: int | None = None) -> dict[str, Any]:
    query = config.clean_text(query, field="query")
    limit = config.clamp_limit(limit)
    wanted = _types(types, IDEA_TYPES)
    embedding = await embed_query(query)
    view = View(_index(), store)
    items = [c for c in (view.card(e.id) for e in await _find(store, query, wanted, limit, embedding)) if c]
    notes = ["Labels and summaries are our words, not Buffett's. Open an item with get_item for its evidence."]
    for note in _index().early_notes():
        hay = f"{note.get('label', '')} {note.get('description', '')}".lower()
        if any(w in hay for w in _WORDS.findall(query.lower()) if len(w) > 3):
            items.append({"id": note["id"], "type": note.get("type"), "label": note.get("label"),
                          "summary": note.get("description"), "origin": "early_years_note"})
    if not items:
        notes.append("Nothing found. Try other words, or find_where_he_wrote for the letters themselves.")
    return finish("search_ideas", _index(), {"query": query, "items": items}, notes)


# --- 2. get_item -------------------------------------------------------------------------------

async def get_item(store: Any, item_id: str, limit: int | None = None) -> dict[str, Any]:
    item_id = config.clean_text(item_id, field="item_id")
    limit = config.clamp_limit(limit, maximum=25)
    idx = _index()
    view = View(idx, store)
    card = view.card(item_id)
    if card is None:
        return finish("get_item", idx, {"item": None}, [
            f"No public item has the id {item_id!r}. Ids come from search_ideas and the other tools."])
    card["evidence"] = await view.evidence(item_id, limit=3)
    links = await store.links(item_id, limit=120)
    neighbours: dict[str, list[dict[str, Any]]] = {}
    shown = 0
    for link in links:
        if shown >= limit * 2:
            break
        shaped = view.link(link, item_id)
        if shaped is None or shaped.get("other") is None:
            continue
        neighbours.setdefault(link.type, []).append(shaped)
        shown += 1
    card["neighbours"] = neighbours
    children = [view.card(c, brief=True) for c in idx.children.get(item_id, [])[:limit]]
    if children:
        card["browse_children"] = [c for c in children if c]
    if card["type"] == "Maxim":
        card.update(await _saying_parts(store, view, item_id))
    return finish("get_item", idx, {"item": card}, [
        "evidence holds pointers: open source_url and find the section and paragraph to read his words."])


# --- 3. list_themes ----------------------------------------------------------------------------

async def list_themes(store: Any, theme: str | None = None, limit: int | None = None) -> dict[str, Any]:
    idx = _index()
    view = View(idx, store)
    limit = config.clamp_limit(limit if limit is not None else 30, maximum=30)
    if not theme:
        tops = [i for i in idx.items.values() if i["type"] == "Theme" and not i["properties"].get("parent_id")]
        tops.sort(key=lambda i: (-(i["properties"].get("browse") or {}).get("count", 0), i["label"]))
        out = []
        for t in tops[:limit]:
            c = view.card(t["id"], brief=True)
            if c is None:
                continue
            c["principles"] = len([k for k in idx.children.get(t["id"], []) if (idx.item(k) or {}).get("type") == "Principle"])
            c["items"] = (t["properties"].get("browse") or {}).get("count")
            out.append(c)
        return finish("list_themes", idx, {"themes": out}, [
            "These are the top themes of the browse tree. Call list_themes with a theme id for its principles."])
    theme_id = config.clean_text(theme, field="theme")
    if idx.item(theme_id) is None:
        matches = [i for i in idx.items.values()
                   if i["type"] in ("Theme", "Principle") and theme_id.lower() in i["label"].lower()]
        if not matches:
            return finish("list_themes", idx, {"theme": None}, [f"No theme or principle matches {theme!r}."])
        theme_id = min(matches, key=lambda i: len(i["label"]))["id"]
    card = view.card(theme_id)
    kids = []
    for kid in idx.children.get(theme_id, [])[:limit]:
        c = view.card(kid, brief=True)
        if c is None:
            continue
        if (idx.item(kid) or {}).get("type") in ("Principle", "Theme"):
            c["examples"] = [x for x in (view.card(g, brief=True) for g in idx.children.get(kid, [])[:3]) if x]
        kids.append(c)
    card["children"] = kids
    return finish("list_themes", idx, {"theme": card}, [
        "Principles group related ideas under a theme. They are editorial groupings in our words."])


# --- 4. trace_idea -----------------------------------------------------------------------------

def _timeline(entity: Any) -> list[dict[str, Any]]:
    tl = (getattr(entity, "fields", None) or {}).get("timeline")
    return [s for s in tl if isinstance(s, dict) and isinstance(s.get("year"), (int, str))] if isinstance(tl, list) else []


async def trace_idea(store: Any, topic: str, year_from: int | None = None, year_to: int | None = None) -> dict[str, Any]:
    topic = config.clean_text(topic, field="topic")
    yf, yt = config.clean_year(year_from, field="year_from"), config.clean_year(year_to, field="year_to")
    idx = _index()
    view = View(idx, store)
    embedding = await embed_query(topic)
    found = await _find(store, topic, TRACE_TYPES, 6, embedding)
    body: dict[str, Any] = {"topic": topic, "idea": None, "steps": [], "changes": []}
    idea = next((e for e in found if e.type != "Claim" and len(_timeline(e)) >= 2), None)
    if idea is not None:
        body["idea"] = view.card(idea.id)
        refs = []
        ranked = getattr(store, "ranked_evidence", None)
        if ranked is not None:
            refs = await ranked(idea.id, embedding=embedding, limit=400)
        best_in_doc: dict[str, dict[str, Any]] = {}
        for ref in refs:
            p = idx.passage(ref.get("passage_id"))
            if p is not None and p["document_id"] not in best_in_doc:
                best_in_doc[p["document_id"]] = ref
        steps = []
        for s in sorted(_timeline(idea), key=lambda s: int(s["year"])):
            doc_id = str(s.get("document_id") or "").removeprefix("document:")
            if _year_ok(int(s["year"]), yf, yt) and not public_index.partnership_year(int(s["year"])) \
                    and view.document_ref(doc_id) is not None:
                steps.append((s, doc_id))
        for i, (s, doc_id) in enumerate(steps):
            doc = view.document_ref(doc_id)
            change = s.get("change_from_previous")
            step = {"year": int(s["year"]), "letter": doc,
                    "change_from_previous": "earliest" if i == 0 else CHANGE_LABELS.get(change)}
            ref = best_in_doc.get(doc_id)
            if ref:
                step["evidence"] = view.pointers([ref], 1)
            body["steps"].append(step)
    # Claims about the topic and the change links between them.
    claims = [e for e in found if e.type == "Claim"]
    sources = [e for e in found if e.type in ("Concept", "Theme", "Framework", "Teaching")]
    about = await asyncio.gather(*(store.links(e.id, types=("ABOUT", "DEVELOPS_THEME"), direction="in", limit=10)
                                   for e in sources))
    claim_ids = list(dict.fromkeys([c.id for c in claims] + [link.source for links in about for link in links]))
    for cid in claim_ids[:12]:
        card = view.card(cid, brief=True)
        if card is None or card["type"] not in ("Claim", "Teaching") or not _year_ok(card.get("year"), yf, yt):
            continue
        changes = [x for x in (view.link(link, cid) for link in await store.links(cid, types=CHANGE_TYPES, limit=10)) if x]
        if not changes:
            continue
        for ch in changes:
            ch["change"] = CHANGE_LABELS.get(ch["type"], ch["type"].lower())
        card["changes"] = sorted(changes, key=lambda c: c.get("year") or 0)
        body["changes"].append(card)
        if len(body["changes"]) >= 5:
            break
    body["changes"].sort(key=lambda c: (c.get("year") or 0, c["id"]))
    notes = [("steps: the idea's timeline, oldest first. change_from_previous is the graph's own label; null means "
             "no label, so do not name a change. Read each step's letter before you describe the change.")]
    if not body["steps"] and not body["changes"]:
        notes.append("No timeline found. Try search_ideas, then get_item, or find_where_he_wrote with a year range.")
    return finish("trace_idea", idx, body, notes)


# --- 5. find_sayings ---------------------------------------------------------------------------

async def _saying_parts(store: Any, view: View, item_id: str) -> dict[str, Any]:
    idx = view.index
    row = idx.item(item_id) or {}
    speakers = []
    sid = (row.get("properties") or {}).get("speaker_id")
    if sid and view.card(sid, brief=True):
        speakers.append(view.card(sid, brief=True))
    if not speakers:
        for link in await store.links(item_id, types=("ATTRIBUTED_TO",), direction="out", limit=3):
            c = view.card(link.target, brief=True)
            if c:
                speakers.append(c)
    occ = [{"passage_id": o["passage_id"]} for o in (row.get("properties") or {}).get("occurrences") or []]
    return {"speaker": speakers, "occurrences": view.pointers(occ, 8),
            "wording": None, "wording_note": "The wording is not served. Open an occurrence's source_url to read it."}


async def find_sayings(store: Any, query: str, speaker: str | None = None, limit: int | None = None) -> dict[str, Any]:
    query = config.clean_text(query, field="query")
    limit = config.clamp_limit(limit)
    idx = _index()
    view = View(idx, store)
    found = await _find(store, query, ("Maxim",), limit * 2, await embed_query(query))
    items = []
    for e in found:
        card = view.card(e.id, brief=True)
        if card is None:
            continue
        card.update(await _saying_parts(store, view, e.id))
        if speaker and not any(speaker.lower() in (s.get("label") or "").lower() for s in card["speaker"]):
            continue
        items.append(card)
        if len(items) >= limit:
            break
    return finish("find_sayings", idx, {"query": query, "items": items}, [
        "Sayings are pointers and our own label. Name the true speaker. Read the words in the letter itself."])


# --- 6. cases_and_lessons ----------------------------------------------------------------------

async def cases_and_lessons(store: Any, query: str, limit: int | None = None) -> dict[str, Any]:
    query = config.clean_text(query, field="query")
    limit = config.clamp_limit(limit, maximum=8)
    idx = _index()
    view = View(idx, store)
    embedding = await embed_query(query)
    found = await _find(store, query, ("Case", "Teaching", "Practice"), limit, embedding)
    items = []
    for e in found:
        card = view.card(e.id)
        if card is None:
            continue
        card["evidence"] = await view.evidence(e.id, embedding=embedding, limit=1)
        if e.type == "Case":
            links = await store.links(e.id, types=LESSON_LINKS, direction="out", limit=8)
            card["lessons"] = [x["other"] for x in (view.link(link, e.id) for link in links) if x and x.get("other")]
        else:
            links = await store.links(e.id, types=("EXEMPLIFIES",), direction="in", limit=6)
            card["cases"] = [x["other"] for x in (view.link(link, e.id) for link in links) if x and x.get("other")][:3]
        items.append(card)
    return finish("cases_and_lessons", idx, {"query": query, "items": items}, [
        ("A case is something that happened; lessons are the ideas the graph links it to. Say what transfers to "
        "the reader's situation and what differs. This is not investment advice.")])


# --- 7. people_and_companies -------------------------------------------------------------------

def _numbers_for(idx: public_index.PublicIndex, subject_id: str) -> list[dict[str, Any]]:
    out = []
    for metric_id, rows in idx.measurements.items():
        years = sorted({_period_year(r) for r in rows if r.get("subject_id") == subject_id
                        and idx.document(r.get("reported_in_doc_id")) is not None} - {None})
        if years:
            m = idx.metrics.get(metric_id) or {}
            out.append({"metric": metric_id, "name": m.get("name"), "values": len(years),
                        "years": f"{years[0]} to {years[-1]}"})
    return sorted(out, key=lambda r: -r["values"])


async def people_and_companies(store: Any, name: str, limit: int | None = None) -> dict[str, Any]:
    name = config.clean_text(name, field="name")
    limit = config.clamp_limit(limit, maximum=25)
    idx = _index()
    view = View(idx, store)
    found = await _find(store, name, ("Person", "Organization"), 4, await embed_query(name))
    exact = _exact_name(idx, name, ("Person", "Organization"))
    if exact and (not found or found[0].id != exact):
        entity = await store.get_entity(exact)
        if entity is not None:
            found = [entity] + [e for e in found if e.id != exact]
    if not found:
        return finish("people_and_companies", idx, {"item": None}, ["No person or company matches that name."])
    main = found[0]
    card = view.card(main.id)
    related = [x for x in (view.link(link, main.id) for link in await store.links(main.id, types=ACTOR_LINKS, limit=80)) if x]
    related.sort(key=lambda r: (r.get("year") or 9999, r["type"]))
    card["related"] = related[:limit]
    if main.type == "Organization":
        card["numbers_available"] = _numbers_for(idx, main.id)
    others = [view.card(e.id, brief=True) for e in found[1:]]
    return finish("people_and_companies", idx, {"item": card, "other_matches": [o for o in others if o]}, [
        "related lists roles, stakes and cases by year. Check other_matches when the name is common."])


# --- 8. company_numbers ------------------------------------------------------------------------

def _period_year(row: dict[str, Any]) -> int | None:
    for key in ("period_end", "period_label"):
        m = re.match(r"(\d{4})", str(row.get(key) or ""))
        if m:
            return int(m.group(1))
    return None


def _match_metric(idx: public_index.PublicIndex, text: str) -> str | None:
    t = text.strip().lower().removeprefix("metric:")
    if t in idx.metrics:
        return t
    want = set(_WORDS.findall(t))
    best, score = None, 0.0
    for mid, m in idx.metrics.items():
        hay = set(_WORDS.findall(f"{mid.replace('_', ' ')} {m.get('name') or ''}".lower()))
        s = len(want & hay) / max(1, len(want))
        if s > score:
            best, score = mid, s
    return best if score >= 0.5 else None


async def company_numbers(store: Any, company: str | None = None, metric: str | None = None,
                          year_from: int | None = None, year_to: int | None = None,
                          limit: int | None = None) -> dict[str, Any]:
    idx = _index()
    view = View(idx, store)
    yf, yt = config.clean_year(year_from, field="year_from"), config.clean_year(year_to, field="year_to")
    limit = config.clamp_limit(limit if limit is not None else 50, maximum=60)
    subject = DEFAULT_COMPANY
    if company:
        company = config.clean_text(company, field="company")
        if idx.item(company) and idx.item(company)["type"] == "Organization":
            subject = company
        elif _exact_name(idx, company, ("Organization",)):
            subject = _exact_name(idx, company, ("Organization",))
        else:
            found = await _find(store, company, ("Organization",), 1, await embed_query(company))
            if not found:
                return finish("company_numbers", idx, {"company": None}, [f"No company matches {company!r}."])
            subject = found[0].id
    body: dict[str, Any] = {"company": view.card(subject, brief=True)}
    if not metric:
        body["metrics"] = _numbers_for(idx, subject)
        return finish("company_numbers", idx, body, ["Call company_numbers again with one metric for its values."])
    metric_id = _match_metric(idx, config.clean_text(metric, field="metric"))
    if metric_id is None:
        body["metrics"] = _numbers_for(idx, subject)
        return finish("company_numbers", idx, body, [f"No metric matches {metric!r}. The metrics for this company are listed."])
    m = idx.metrics[metric_id]
    body["metric"] = {"id": metric_id, "name": m.get("name"), "unit": m.get("unit"), "definition": m.get("definition")}
    rows = [r for r in idx.measurements.get(metric_id, []) if r.get("subject_id") == subject
            and _year_ok(_period_year(r), yf, yt) and idx.document(r.get("reported_in_doc_id")) is not None]
    rows.sort(key=lambda r: (str(r.get("period_end") or r.get("period_label")), str(r.get("reported_in_doc_id"))))
    # Later letters reprint old figures in their tables, and the release links each reprint to the
    # value it repeats (restates_id). Keep the first printing; keep a reprint only when the value it
    # repeats is not in this answer (for example, it falls in a letter the gateway leaves out).
    shown = {r.get("id") for r in rows}
    before = len(rows)
    rows = [r for r in rows if not r.get("restates_id") or r.get("restates_id") not in shown]
    restated = before - len(rows)
    values = []
    for r in rows[:limit]:
        values.append({
            "period": r.get("period_label"), "period_end": r.get("period_end"), "value": r.get("value"),
            "printed": r.get("value_text"), "unit": r.get("unit"), "scale": r.get("scale"), "basis": r.get("basis"),
            "reported_in": view.document_ref(r.get("reported_in_doc_id")), "source_cell": r.get("source_id"),
            "same_year_report": r.get("is_contemporaneous"), "restates": r.get("restates_id"),
            "doubtful": r.get("suspect") or None, "measurement_id": r.get("id"),
        })
    body["values"] = values
    notes = ["Each value names the letter that reports it. same_year_report false means a later letter restated it."]
    if restated:
        notes.append(f"{restated} reprints of the same figures in later letters are left out.")
    if len(rows) > limit:
        notes.append(f"{len(rows) - limit} more values. Narrow the years.")
    return finish("company_numbers", idx, body, notes)


# --- 9. find_where_he_wrote --------------------------------------------------------------------

async def find_where_he_wrote(store: Any, query: str, year_from: int | None = None, year_to: int | None = None,
                              document: str | None = None, limit: int | None = None) -> dict[str, Any]:
    query = config.clean_text(query, field="query")
    yf, yt = config.clean_year(year_from, field="year_from"), config.clean_year(year_to, field="year_to")
    limit = config.clamp_limit(limit, maximum=8)
    idx = _index()
    view = View(idx, store)
    kwargs: dict[str, Any] = {"embedding": await embed_query(query), "limit": limit * 2, "year_from": yf, "year_to": yt}
    if document:
        kwargs["document_id"] = config.clean_text(document, field="document")
    ranked = await store.search_passages(query, **kwargs)
    items = []
    for pid, score in ranked:
        ptr = view.pointer(pid)
        if ptr is None:
            continue
        ptr["score"] = round(float(score), 3)
        excerpt = await view.excerpt(pid)
        ptr["excerpt"] = excerpt
        if excerpt is None:
            ptr["excerpt_note"] = "No public excerpt for this passage. Read it at source_url."
        items.append(ptr)
        if len(items) >= limit:
            break
    return finish("find_where_he_wrote", idx, {"query": query, "items": items}, [
        "Each result is a pointer. An excerpt appears only where the public excerpt table holds one, at most 90 words.",
        "Quote only words inside an excerpt, and cite the letter, section and paragraph."])


# --- 10. about_this_graph ----------------------------------------------------------------------

async def about_this_graph(store: Any) -> dict[str, Any]:
    idx = _index()
    by_type: dict[str, int] = {}
    for i in idx.items.values():
        by_type[i["type"]] = by_type.get(i["type"], 0) + 1
    years = sorted(d.get("report_year") for d in (idx.document(k) for k in idx.documents)
                   if d is not None and isinstance(d.get("report_year"), int))
    body = {
        "name": "Buffett Legacy Open Knowledge Graph",
        "about": ("A map of how Warren Buffett thought: his ideas, lessons, cases, sayings and the numbers he "
                  "reported, built from his letters to Berkshire Hathaway shareholders. The letters are the evidence."),
        "release": idx.release, "graph_build_id": idx.graph_build_id, "gateway_version": config.GATEWAY_VERSION,
        "schema_version": config.SCHEMA_VERSION,
        "letters": f"{years[0]} to {years[-1]}" if years else None,
        "counts": idx.counts, "items_by_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])),
        "rules": [
            "No letter text beyond the public excerpts, at most 90 words each, and only from find_where_he_wrote.",
            "Sayings are served as pointers and our own label, never their wording.",
            "Partnership-era letters (1957 to 1970) are left out." if not config.EARLY_YEARS_ENABLED
            else "Partnership-era notes in our own words are included after review. They are never quotes.",
            "Labels and summaries are ours, checked against every letter passage before release.",
        ],
        "limits": {"answer_characters": config.ANSWER_MAX_CHARS, "excerpt_words_per_answer": config.ANSWER_EXCERPT_WORDS,
                   "results_per_call": config.MAX_LIMIT},
        "licence": {"data": config.DATA_LICENSE, "url": config.DATA_LICENSE_URL, "credit_line": config.CREDIT_LINE,
                    "code": "Apache-2.0", "letters": "Not covered. Warren E. Buffett and Berkshire Hathaway Inc. hold them."},
        "contact": config.CONTACT,
        "documents": f"{config.PUBLIC_URL}/docs",
    }
    return finish("about_this_graph", idx, body)
