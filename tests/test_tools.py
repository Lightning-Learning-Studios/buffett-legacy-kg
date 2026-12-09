"""Tool contracts against the fake store: what each tool returns and in what shape."""
from __future__ import annotations

import asyncio

import pytest

from gateway import server, tools
from tests.conftest import P1, P3, run


def test_ten_read_only_tools_and_no_query_tool():
    listed = asyncio.run(server.mcp.list_tools())
    names = {t.name for t in listed}
    assert names == {"search_ideas", "get_item", "list_themes", "trace_idea", "find_sayings", "cases_and_lessons",
                     "people_and_companies", "company_numbers", "find_where_he_wrote", "about_this_graph"}
    for t in listed:
        assert t.annotations.readOnlyHint is True and t.annotations.destructiveHint is False
        assert not {"cypher", "sql", "query_text", "statement"} & set(t.inputSchema.get("properties", {}))


def test_search_ideas_returns_release_labels(store):
    out = run(tools.search_ideas(store, "float"))
    ids = [i["id"] for i in out["items"]]
    assert "concept:float" in ids
    card = next(i for i in out["items"] if i["id"] == "concept:float")
    assert card["label"] == "Float as cheap funding" and card["summary"].startswith("Our note")
    assert card["theme"] == {"id": "theme:top-insurance", "label": "Insurance and float"}


def test_search_ideas_refuses_unknown_types_and_empty_queries(store):
    with pytest.raises(ValueError):
        run(tools.search_ideas(store, "float", types=["Passage"]))
    with pytest.raises(ValueError):
        run(tools.search_ideas(store, "   "))
    with pytest.raises(ValueError):
        run(tools.search_ideas(store, "x" * 501))


def test_get_item_has_pointers_and_neighbours(store):
    out = run(tools.get_item(store, "concept:float"))
    item = out["item"]
    ev = item["evidence"][0]
    assert ev["passage_id"] == P1 and ev["section"] == "Insurance Operations" and ev["paragraph"] == 3
    assert ev["source_url"] == "https://example.org/letters/1990.pdf#page=5"
    assert ev["char_start"] == 0 and ev["doc_char_start"] == 100
    assert "EXEMPLIFIES" in item["neighbours"] and "ABOUT" in item["neighbours"]
    other = item["neighbours"]["EXEMPLIFIES"][0]["other"]
    assert other == {"id": "case:acme-1990", "type": "Case", "label": "Acme Insurance purchase",
                     "summary": "Our note: a buy that showed underwriting discipline.", "year": 1990}


def test_get_item_unknown_id(store):
    out = run(tools.get_item(store, "concept:nope"))
    assert out["item"] is None and "No public item" in out["notes"][0]


def test_list_themes_tree(store):
    top = run(tools.list_themes(store))
    assert [t["id"] for t in top["themes"]] == ["theme:top-insurance"]
    assert top["themes"][0]["principles"] == 1
    one = run(tools.list_themes(store, "theme:top-insurance"))
    kid = one["theme"]["children"][0]
    assert kid["id"] == "principle:top-insurance.float-discipline"
    assert [x["id"] for x in kid["examples"]] == ["concept:float", "teaching:price-discipline"]
    by_name = run(tools.list_themes(store, "float discipline"))
    assert by_name["theme"]["id"] == "principle:top-insurance.float-discipline"


def test_trace_idea_steps_and_changes(store):
    out = run(tools.trace_idea(store, "float"))
    assert out["idea"]["id"] == "concept:float"
    years = [s["year"] for s in out["steps"]]
    assert years == [1990, 2001]  # 1962 is a Partnership year
    assert out["steps"][0]["change_from_previous"] == "earliest"
    assert out["steps"][1]["change_from_previous"] == "revised"
    assert out["steps"][0]["letter"]["document_id"] == "letter-1990"
    change = next(c for c in out["changes"] if c["id"] == "claim:float-cost-2001")
    assert change["changes"][0]["change"] == "revised"
    assert run(tools.trace_idea(store, "float", year_from=2000))["steps"][0]["year"] == 2001


def test_trace_idea_refuses_bad_years(store):
    with pytest.raises(ValueError):
        run(tools.trace_idea(store, "float", year_from=12))


def test_find_sayings_pointers_and_speaker(store):
    out = run(tools.find_sayings(store, "tide sailor"))
    s = out["items"][0]
    assert s["id"] == "maxim:tide-sailor" and s["label"] == "Old sailor on low tides"
    assert s["speaker"] == [{"id": "person:old-sailor", "type": "Person", "label": "Old Sailor"}]
    assert s["occurrences"][0]["passage_id"] == P3 and s["wording"] is None
    assert run(tools.find_sayings(store, "tide", speaker="nobody"))["items"] == []


def test_cases_and_lessons(store):
    out = run(tools.cases_and_lessons(store, "acme purchase"))
    case = next(i for i in out["items"] if i["id"] == "case:acme-1990")
    assert {lesson["id"] for lesson in case["lessons"]} == {"teaching:price-discipline", "concept:float"}
    assert case["evidence"][0]["section"] == "Managers"
    lesson = next(i for i in out["items"] if i["id"] == "teaching:price-discipline")
    assert lesson["cases"][0]["id"] == "case:acme-1990"


def test_people_and_companies(store):
    out = run(tools.people_and_companies(store, "berkshire hathaway"))
    assert out["item"]["id"] == "organization:berkshire-hathaway"
    assert out["item"]["numbers_available"] == [{"metric": "float", "name": "Insurance float", "values": 2,
                                                 "years": "1990 to 2001"}]
    types = {r["type"] for r in out["item"]["related"]}
    assert types == {"HELD_STAKE_IN", "HELD_ROLE_AT"}


def test_company_numbers(store):
    listing = run(tools.company_numbers(store))
    assert listing["company"]["id"] == "organization:berkshire-hathaway" and listing["metrics"][0]["metric"] == "float"
    out = run(tools.company_numbers(store, "Berkshire Hathaway", "insurance float"))
    assert [v["period"] for v in out["values"]] == ["1990", "2001"]  # 1962 left out
    first = out["values"][0]
    assert first["printed"] == "1,600" and first["source_cell"] == "letter-1990:t001:r002c03"
    assert first["reported_in"]["document_id"] == "letter-1990" and first["basis"] == "year-end float"
    one_year = run(tools.company_numbers(store, None, "float", year_from=2001, year_to=2001))
    assert [v["period"] for v in one_year["values"]] == ["2001"]
    unknown = run(tools.company_numbers(store, None, "zzz qqq"))
    assert "No metric matches" in unknown["notes"][0]


def test_find_where_he_wrote_pointers_and_excerpts(store):
    out = run(tools.find_where_he_wrote(store, "float"))
    pids = [i["passage_id"] for i in out["items"]]
    assert pids[0] == P1
    first = out["items"][0]
    assert first["excerpt"]["cut"] is True and first["excerpt"]["words"] == 90
    third = next(i for i in out["items"] if i["passage_id"] == P3)
    assert third["excerpt"]["text"].startswith("EXCERPTWORD a short")
    no_excerpt = next(i for i in out["items"] if i["excerpt"] is None)
    assert "No public excerpt" in no_excerpt["excerpt_note"]


def test_about_this_graph(store):
    out = run(tools.about_this_graph(store))
    assert out["release"] == "0.0.1-test" and out["contact"] == "hello@lightningstudios.ai"
    assert out["letters"] == "1990 to 2001"
    assert out["licence"]["data"] == "CC-BY-4.0"
