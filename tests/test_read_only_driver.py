"""The gateway's Neo4j login could write (the graph runs Neo4j Community, which has no roles), so every
session the gateway opens must be a READ session. These tests prove it without a database."""
from __future__ import annotations

import asyncio
import sys
import types

import pytest

neo4j = pytest.importorskip("neo4j")

from gateway import backend


class FakeDriver:
    def __init__(self) -> None:
        self.sessions: list[dict] = []
        self.closed = False

    def session(self, **kwargs):
        self.sessions.append(kwargs)
        return object()

    async def close(self) -> None:
        self.closed = True


def test_every_session_is_read_only_even_when_a_caller_asks_for_write():
    raw = FakeDriver()
    driver = backend.ReadOnlyDriver(raw)

    driver.session(database="neo4j")
    driver.session(database="neo4j", default_access_mode=neo4j.WRITE_ACCESS)

    assert [s["default_access_mode"] for s in raw.sessions] == [neo4j.READ_ACCESS, neo4j.READ_ACCESS]
    assert raw.sessions[0]["database"] == "neo4j"


def test_the_wrapper_offers_no_path_around_sessions():
    driver = backend.ReadOnlyDriver(FakeDriver())
    # execute_query and friends would bypass the session's access mode, so the wrapper must not offer them.
    public = {name for name in dir(driver) if not name.startswith("_")}
    assert public == {"session", "close"}


def test_close_reaches_the_real_driver():
    raw = FakeDriver()
    asyncio.run(backend.ReadOnlyDriver(raw).close())
    assert raw.closed


def test_open_store_wraps_the_driver(monkeypatch):
    made: dict = {}

    class FakeStore:
        def __init__(self, driver):
            made["driver"] = driver

    fake_store_module = types.ModuleType("graph.neo4j_store")
    fake_store_module.Neo4jStore = FakeStore
    monkeypatch.setitem(sys.modules, "graph.neo4j_store", fake_store_module)
    monkeypatch.setattr(neo4j.AsyncGraphDatabase, "driver", staticmethod(lambda *a, **k: FakeDriver()))
    monkeypatch.setenv("NEO4J_URI", "bolt://example.invalid:7687")
    monkeypatch.setenv("NEO4J_PASSWORD", "not-a-real-password")

    backend.open_store()

    assert isinstance(made["driver"], backend.ReadOnlyDriver)
