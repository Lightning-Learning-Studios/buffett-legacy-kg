"""Shared test setup. No test needs Neo4j, Supabase or DeepInfra.

``FakeStore`` stands in for the chat service's ``Neo4jStore``. It holds text the gateway must never
pass on: full passage text, evidence quotes, link reasons, saying wording and its own labels. Each
carries a marker word, and ``FORBIDDEN`` lists them.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from gateway import config, public_index
from gateway.backend import Entity, Excerpt, Link, Passage
from tests.fixtures import make_release

FORBIDDEN = ("LETTERTEXT", "QUOTEMARKER", "REASONMARKER", "QUALMARKER", "SAYINGWORDS", "STOREONLY", "TIMELINENOTE",
             "PARTNERSHIPEXCERPT", "WITHHELDITEM")


def run(coro):
    return asyncio.run(coro)


def long_text(marker: str, n: int) -> str:
    return " ".join(f"{marker}{i}" for i in range(n))


def ref(pid: str, start: int = 0, end: int = 20) -> dict[str, Any]:
    return {"passage_id": pid, "start": start, "end": end, "quote": "QUOTEMARKER the exact words"}


P1, P2, P3, PP = ("letter-1990:p0001-aaaa1111", "letter-1990:p0002-bbbb2222", "letter-2001:p0001-cccc3333",
                  "partnership-1962:p0001-dddd4444")


class FakeStore:
    name = "fake"

    def __init__(self):
        def ent(id_, type_, year=None, refs=(), **fields):
            return Entity(id=id_, type=type_, label=f"STOREONLY label of {id_}", description=f"STOREONLY {id_} float",
                          origin="stated", evidence_refs=list(refs), report_year=year, fields=fields,
                          private={"description": "STOREONLY private original"})

        self.entities = {e.id: e for e in [
            ent("concept:float", "Concept", 1990, [ref(P1), ref(P3)], timeline=[
                {"year": 1990, "document_id": "document:letter-1990", "line": "TIMELINENOTE one"},
                {"year": 1962, "document_id": "partnership-1962", "line": "TIMELINENOTE early"},
                {"year": 2001, "document_id": "letter-2001", "change_from_previous": "REVISES", "line": "TIMELINENOTE two"},
            ]),
            ent("teaching:price-discipline", "Teaching", 1990, [ref(P1)], wording="SAYINGWORDS teaching wording"),
            ent("case:acme-1990", "Case", 1990, [ref(P2)]),
            ent("maxim:tide-sailor", "Maxim", 2001, [ref(P3)], exact_words="SAYINGWORDS the sailor counts the falling tide",
                speaker_label="Old Sailor"),
            ent("person:old-sailor", "Person"),
            ent("person:warren-buffett", "Person"),
            ent("organization:berkshire-hathaway", "Organization"),
            ent("organization:acme-insurance", "Organization"),
            ent("claim:float-cost-1990", "Claim", 1990, [ref(P1)]),
            ent("claim:float-cost-2001", "Claim", 2001, [ref(P3)]),
            ent("concept:early-idea", "Concept", 1962, [ref(PP)]),
            ent("concept:withheld", "Concept", 1990, [ref(P1)]),  # in the graph, not in the release
        ]}
        self.entities["concept:withheld"].label = "WITHHELDITEM float"

        def link(type_, s, t, year=None, origin="stated"):
            return Link(type=type_, source=s, target=t, origin=origin, evidence_refs=[ref(P2)],
                        reason="REASONMARKER why", qualifiers={"wording": "QUALMARKER words", "role": "x"},
                        report_year=year, id=f"{type_}:{s}:{t}")

        self.links_ = [
            link("EXEMPLIFIES", "case:acme-1990", "teaching:price-discipline", 1990),
            link("EXEMPLIFIES", "case:acme-1990", "concept:float", 1990),
            link("ABOUT", "claim:float-cost-1990", "concept:float", 1990),
            link("ABOUT", "claim:float-cost-2001", "concept:float", 2001),
            link("REVISES", "claim:float-cost-2001", "claim:float-cost-1990", 2001),
            link("ATTRIBUTED_TO", "maxim:tide-sailor", "person:old-sailor", 2001),
            link("HELD_STAKE_IN", "organization:berkshire-hathaway", "organization:acme-insurance", 1990),
            link("HELD_ROLE_AT", "person:warren-buffett", "organization:berkshire-hathaway", 1990),
            link("GROUNDS", "concept:early-idea", "concept:float", 1962),
            link("RELATED", "concept:withheld", "concept:float", 1990),
            link("RELATED", "teaching:price-discipline", "concept:float", 1990, origin="distilled"),
        ]
        self.passages = {
            P1: Passage(id=P1, document_id="letter-1990", order=1, text=long_text("LETTERTEXT", 300)),
            P2: Passage(id=P2, document_id="letter-1990", order=2, text=long_text("LETTERTEXT", 200)),
            P3: Passage(id=P3, document_id="letter-2001", order=1, text=long_text("LETTERTEXT", 200)),
            PP: Passage(id=PP, document_id="partnership-1962", order=1, text=long_text("LETTERTEXT", 100)),
        }
        self.excerpts = {
            P1: Excerpt(passage_id=P1, text=long_text("EXCERPTWORD", 120)),  # longer than 90 words: must be cut
            P3: Excerpt(passage_id=P3, text="EXCERPTWORD a short public excerpt with SAYINGWORDS inside"),
            PP: Excerpt(passage_id=PP, text="PARTNERSHIPEXCERPT words"),
        }
        self.calls: list[str] = []

    async def health(self):
        return {"backend": self.name, "ok": True, "passages": len(self.passages)}

    async def get_entity(self, entity_id):
        return self.entities.get(entity_id)

    async def find_entities(self, query, *, types=(), limit=5, embedding=None):
        self.calls.append("find_entities")
        words = [w for w in query.lower().replace("'", " ").split() if len(w) > 2]
        pool = [e for e in self.entities.values() if not types or e.type in types]
        scored = sorted(pool, key=lambda e: (-sum(w in f"{e.id} {e.label} {e.description}".lower() for w in words), e.id))
        return scored[:limit]

    async def links(self, entity_id, *, types=(), direction="both", limit=50):
        out = []
        for link in self.links_:
            if types and link.type not in types:
                continue
            out_ok = direction in ("both", "out") and link.source == entity_id
            if out_ok or direction in ("both", "in") and link.target == entity_id:
                out.append(link)
        return out[:limit]

    async def evidence_for(self, item_id):
        e = self.entities.get(item_id)
        return list(e.evidence_refs) if e else []

    async def ranked_evidence(self, item_id, *, embedding=None, limit=3):
        refs = await self.evidence_for(item_id)
        return [{**r, "document_id": self.passages[r["passage_id"]].document_id, "score": 0.5} for r in refs][:limit]

    async def search_passages(self, query, *, embedding=None, limit=5, year_from=None, year_to=None, document_id=None):
        self.calls.append("search_passages")
        ids = [PP, P1, P3, P2]  # the Partnership passage first: the gateway must drop it
        return [(pid, 0.9 - i * 0.1) for i, pid in enumerate(ids)][:limit]

    async def excerpt_for(self, passage_id):
        return self.excerpts.get(passage_id)

    async def get_passage(self, passage_id):
        return self.passages.get(passage_id)

    async def close(self):
        return None


@pytest.fixture(autouse=True)
def release(tmp_path, monkeypatch):
    """A fresh synthetic release and strict defaults for every test."""
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    data = make_release.write(tmp_path)
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "EARLY_YEARS_ENABLED", False)
    public_index.set_index(public_index.load(data))
    yield data
    public_index.set_index(None)


@pytest.fixture
def store():
    return FakeStore()


def dump(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)
