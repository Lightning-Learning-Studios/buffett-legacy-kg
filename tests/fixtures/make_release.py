"""Writes a tiny synthetic release (the data/ layout of oracle_kg.open_release) for the tests.

Every word here is invented. Markers in capitals (LETTERTEXT, EXCERPTWORD and the others) let the
tests prove which text reaches an answer and which never does.
"""
from __future__ import annotations

import json
from pathlib import Path

DOCS = [
    {"id": "letter-1990", "kind": "annual_letter", "title": "Chairman's Letter, 1990", "report_year": 1990,
     "official_url": "https://example.org/letters/1990.pdf"},
    {"id": "letter-2001", "kind": "annual_letter", "title": "Chairman's Letter, 2001", "report_year": 2001,
     "official_url": "https://example.org/letters/2001.html"},
    {"id": "partnership-1962", "kind": "partnership_letter", "title": "Partnership Letter, 1962", "report_year": 1962,
     "official_url": "https://example.org/partnership/1962.html"},
]
PASSAGES = [
    {"id": "letter-1990:p0001-aaaa1111", "document_id": "letter-1990", "ord": 1, "paragraph_number": 3, "page_number": 5,
     "section_heading": "Insurance Operations", "char_start": 100, "char_end": 900},
    {"id": "letter-1990:p0002-bbbb2222", "document_id": "letter-1990", "ord": 2, "paragraph_number": 7, "page_number": 6,
     "section_heading": "Managers", "char_start": 900, "char_end": 1500},
    {"id": "letter-2001:p0001-cccc3333", "document_id": "letter-2001", "ord": 1, "paragraph_number": 2,
     "section_heading": "Float", "char_start": 50, "char_end": 600},
    {"id": "partnership-1962:p0001-dddd4444", "document_id": "partnership-1962", "ord": 1, "paragraph_number": 1,
     "section_heading": "The Year", "char_start": 0, "char_end": 400},
]


def node(id_, type_, label, summary=None, year=None, **props):
    return {"id": id_, "type": type_, "label": label, "summary": summary, "origin": "stated", "status": "candidate",
            "report_year": year, "properties": props, "provenance": {"stage": "test"}}


NODES = [
    node("concept:float", "Concept", "Float as cheap funding", "Our note: money held before claims are paid.", 1990,
         theme_id="theme:top-insurance", parent_id="principle:top-insurance.float-discipline", salience=0.9),
    node("teaching:price-discipline", "Teaching", "Write only well-priced policies", "Our note: walk away from bad prices.",
         1990, parent_id="principle:top-insurance.float-discipline", salience=0.5),
    node("case:acme-1990", "Case", "Acme Insurance purchase", "Our note: a buy that showed underwriting discipline.", 1990),
    node("maxim:tide-sailor", "Maxim", "Old sailor on low tides", None, 2001, speaker_id="person:old-sailor",
         occurrences=[{"passage_id": "letter-2001:p0001-cccc3333", "report_year": 2001}]),
    node("person:old-sailor", "Person", "Old Sailor", None, None, name="Old Sailor"),
    node("person:warren-buffett", "Person", "Warren Buffett", None, None, name="Warren Buffett"),
    node("organization:berkshire-hathaway", "Organization", "Berkshire Hathaway", None, None, name="Berkshire Hathaway"),
    node("organization:acme-insurance", "Organization", "Acme Insurance", None, None, name="Acme Insurance"),
    node("theme:top-insurance", "Theme", "Insurance and float", "Our note: the insurance engine.", None,
         explore={"kind": "theme", "depth": 0, "count": 40}),
    node("principle:top-insurance.float-discipline", "Principle", "Float discipline", "Our note: grow float only at a fair cost.",
         None, tier="principle", explore={"kind": "grouping", "depth": 1, "count": 12}),
    node("claim:float-cost-1990", "Claim", "Float cost below zero in 1990", "Our note: the 1990 view.", 1990),
    node("claim:float-cost-2001", "Claim", "Float cost view revised in 2001", "Our note: the 2001 view.", 2001),
    node("concept:early-idea", "Concept", "An early-years idea", "Our note on the Partnership years.", 1962),
    node("letter-1990:p0001-aaaa1111", "Passage", "1990 letter, passage 1"),
]
METRICS = [{"metric_id": "float", "name": "Insurance float", "unit": "USD", "definition": "Our definition of float."}]
MEASUREMENTS = [
    {"id": "measurement:letter-1990:float:1", "metric_id": "float", "subject_id": "organization:berkshire-hathaway",
     "period_label": "1990", "period_end": "1990-12-31", "value": 1.6e9, "value_text": "1,600", "unit": "USD",
     "scale": 1e6, "basis": "year-end float", "reported_in_doc_id": "letter-1990", "source_id": "letter-1990:t001:r002c03",
     "is_contemporaneous": True},
    {"id": "measurement:letter-2001:float:1", "metric_id": "float", "subject_id": "organization:berkshire-hathaway",
     "period_label": "2001", "period_end": "2001-12-31", "value": 3.5e10, "value_text": "35,500", "unit": "USD",
     "scale": 1e6, "reported_in_doc_id": "letter-2001", "source_id": "letter-2001:t002:r001c02", "is_contemporaneous": True},
    {"id": "measurement:partnership-1962:float:1", "metric_id": "float", "subject_id": "organization:berkshire-hathaway",
     "period_label": "1962", "period_end": "1962-12-31", "value": 1.0, "value_text": "1", "unit": "USD",
     "reported_in_doc_id": "partnership-1962", "source_id": "partnership-1962:t001:r001c01", "is_contemporaneous": True},
]
EARLY_YEARS = [{"id": "early:note-1", "type": "Note", "label": "Partnership yardstick note",
                "description": "Our own words on measuring against the index, early years.", "origin": "distilled"}]


def write(root: Path, *, early_years: bool = False) -> Path:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    files = {"documents": DOCS, "passages": PASSAGES, "nodes": NODES, "metrics": METRICS, "measurements": MEASUREMENTS}
    if early_years:
        files["early_years"] = EARLY_YEARS
    for name, rows in files.items():
        (data / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (data / "manifest.json").write_text(json.dumps({"release": "0.0.1-test", "graph_build_id": "b-test"}), encoding="utf-8")
    return data
