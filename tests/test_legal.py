"""The hard legal rules. Each test runs every tool and checks the whole answer."""
from __future__ import annotations

import json
import re

import pytest

from gateway import config, public_index, server, tools, view
from tests.conftest import FORBIDDEN, dump, run

CALLS = [
    ("search_ideas", lambda s: tools.search_ideas(s, "float early idea withheld")),
    ("search_ideas", lambda s: tools.search_ideas(s, "partnership yardstick index")),
    ("get_item", lambda s: tools.get_item(s, "concept:float", limit=25)),
    ("get_item", lambda s: tools.get_item(s, "maxim:tide-sailor")),
    ("get_item", lambda s: tools.get_item(s, "teaching:price-discipline")),
    ("list_themes", lambda s: tools.list_themes(s)),
    ("list_themes", lambda s: tools.list_themes(s, "theme:top-insurance")),
    ("trace_idea", lambda s: tools.trace_idea(s, "float")),
    ("find_sayings", lambda s: tools.find_sayings(s, "tide sailor")),
    ("cases_and_lessons", lambda s: tools.cases_and_lessons(s, "acme purchase float")),
    ("people_and_companies", lambda s: tools.people_and_companies(s, "berkshire")),
    ("company_numbers", lambda s: tools.company_numbers(s, None, "float")),
    ("find_where_he_wrote", lambda s: tools.find_where_he_wrote(s, "float", limit=8)),
    ("about_this_graph", lambda s: tools.about_this_graph(s)),
]


def all_answers(store):
    return [(name, run(make(store))) for name, make in CALLS]


def strings(value, path=""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, f"{path}.{k}")
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, f"{path}[]")


def without_excerpts(out):
    """The answer with its public excerpt texts removed (they are checked by their own test)."""
    clean = json.loads(dump(out))
    for item in clean.get("items", []):
        if isinstance(item, dict) and isinstance(item.get("excerpt"), dict):
            item["excerpt"]["text"] = None
    return clean


def test_no_letter_text_quotes_reasons_or_store_text_ever(store):
    for name, out in all_answers(store):
        text = dump(without_excerpts(out))
        for marker in FORBIDDEN:
            assert marker not in text, f"{name} leaked {marker}"


def test_excerpts_only_from_find_where_he_wrote_and_at_most_90_words(store):
    for name, out in all_answers(store):
        for path, value in strings(out):
            if "EXCERPTWORD" in value:
                assert name == "find_where_he_wrote", f"{name} returned an excerpt at {path}"
                assert path == ".items[].excerpt.text"
                assert len(value.split()) <= config.EXCERPT_MAX_WORDS


def test_no_string_longer_than_90_words_in_any_answer(store):
    for name, out in all_answers(store):
        for path, value in strings(out):
            assert len(value.split()) <= config.EXCERPT_MAX_WORDS, f"{name} {path}"


def test_answer_excerpt_budget(store, monkeypatch):
    monkeypatch.setattr(config, "ANSWER_EXCERPT_WORDS", 90)
    out = run(tools.find_where_he_wrote(store, "float", limit=8))
    total = sum(len(i["excerpt"]["text"].split()) for i in out["items"] if i.get("excerpt") and i["excerpt"].get("text"))
    assert total <= 90
    assert any(i.get("excerpt") and i["excerpt"].get("text") is None for i in out["items"])  # budget spent


def test_sayings_never_carry_wording_or_summary(store):
    for out in (run(tools.find_sayings(store, "tide")), run(tools.get_item(store, "maxim:tide-sailor"))):
        text = dump(out)
        assert "SAYINGWORDS" not in text and "EXCERPTWORD" not in text
        saying = out["items"][0] if "items" in out else out["item"]
        assert "summary" not in saying and saying["wording"] is None


def test_partnership_years_are_left_out_by_default(store):
    for name, out in all_answers(store):
        text = dump(out)
        assert "partnership-1962" not in text, name
        assert "concept:early-idea" not in text, name
        assert "early:note-1" not in text, name
        assert not re.search(r'"year": 19(5[7-9]|6\d|70)\b', text), name


def test_early_years_switch_turns_on_the_notes_only(store, monkeypatch, tmp_path):
    from tests.fixtures import make_release

    data = make_release.write(tmp_path / "with-early", early_years=True)
    public_index.set_index(public_index.load(data))
    assert "early:note-1" not in dump(run(tools.search_ideas(store, "partnership yardstick index")))
    monkeypatch.setattr(config, "EARLY_YEARS_ENABLED", True)
    out = run(tools.search_ideas(store, "partnership yardstick index"))
    assert "early:note-1" in dump(out)
    assert "Partnership-era notes" in dump(run(tools.about_this_graph(store)))
    # Letter text stays out whatever the switch says.
    for name, answer in all_answers(store):
        for marker in ("LETTERTEXT", "QUOTEMARKER", "SAYINGWORDS", "STOREONLY", "PARTNERSHIPEXCERPT"):
            assert marker not in dump(without_excerpts(answer)), name
        assert "PARTNERSHIPEXCERPT" not in dump(answer), name


def test_the_early_years_switch_is_off_by_default():
    import importlib
    import os

    os.environ.pop("BUFFETT_KG_EARLY_YEARS", None)
    fresh = importlib.reload(config)
    try:
        assert fresh.EARLY_YEARS_ENABLED is False
        assert fresh.EXCERPT_MAX_WORDS == 90
        assert fresh.OPEN_ACCESS is False and fresh.REQUIRE_API_KEY is True
    finally:
        importlib.reload(config)


def test_items_the_release_left_out_never_appear(store):
    for name, out in all_answers(store):
        assert "concept:withheld" not in dump(out), name


def test_distilled_links_never_appear(store):
    out = run(tools.get_item(store, "teaching:price-discipline"))
    related = out["item"]["neighbours"].get("RELATED", [])
    assert related == []


def test_every_answer_has_provenance_and_disclaimer(store):
    for name, out in all_answers(store):
        assert out["provenance"].startswith("Buffett Legacy Open Knowledge Graph, release 0.0.1-test"), name
        assert out["disclaimer"] == config.DISCLAIMER, name
        assert "not affiliated with Berkshire Hathaway" in out["disclaimer"]
        assert "not investment advice" in out["disclaimer"]


def test_server_instructions_carry_the_disclaimer_and_contact():
    assert config.DISCLAIMER in server.INSTRUCTIONS
    assert "hello@lightningstudios.ai" in server.INSTRUCTIONS


def test_every_answer_fits_the_size_cap(store, monkeypatch):
    monkeypatch.setattr(config, "ANSWER_MAX_CHARS", 2500)
    for name, out in all_answers(store):
        assert len(json.dumps(out, ensure_ascii=False, default=str)) <= 2500, name


def test_cap_cuts_lists_and_says_so():
    payload = {"tool": "t", "items": [{"label": "x" * 100} for _ in range(50)], "notes": []}
    out = view.cap(payload, limit=2000)
    assert len(json.dumps(out)) <= 2000 and out["truncated"] is True and len(out["items"]) < 50
    assert "cut to fit" in out["notes"][-1]


def test_long_strings_are_dropped_wherever_they_sit():
    body, n = view._drop_long_strings({"a": [{"b": "w " * 91}], "c": "short"})
    assert n == 1 and body == {"a": [{"b": None}], "c": "short"}


@pytest.mark.parametrize("excerpt_words,expected", [(10, 10), (90, 90), (120, 90)])
def test_excerpt_budget_take(excerpt_words, expected):
    budget = view.ExcerptBudget(1000)
    text, cut = budget.take(" ".join(["w"] * excerpt_words))
    assert len(text.split()) == expected and cut is (excerpt_words > 90)
