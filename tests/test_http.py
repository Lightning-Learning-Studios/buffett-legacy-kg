"""HTTP: keys, the sign-in-free door, rate limits, public routes and the access log."""
from __future__ import annotations

import asyncio
import json
import logging

import pytest
from starlette.datastructures import Headers
from starlette.testclient import TestClient

from gateway import config, server
from gateway.ratelimit import FailedAuthLimiter, RateLimiter
from tests.conftest import FakeStore

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "Host": "localhost"}
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def call(name, arguments, id_=2):
    return {"jsonrpc": "2.0", "id": id_, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    server._key_cache.clear()
    server._bad_key_cache.clear()
    server.set_store(FakeStore())
    from apikeys import store

    monkeypatch.setattr(store, "configured", lambda: False)
    monkeypatch.setattr(config, "API_KEYS", {"bk_static_test_key"})
    monkeypatch.setattr(config, "REQUIRE_API_KEY", True)
    monkeypatch.setattr(config, "OPEN_ACCESS", False)
    yield
    server.set_store(None)


def client():
    return TestClient(server.build_http_app(), base_url="http://localhost")


def test_extracts_header_and_bearer_keys():
    assert server.extract_api_key(Headers({"x-api-key": "  bk_header  "})) == "bk_header"
    assert server.extract_api_key(Headers({"authorization": "Bearer bk_bearer"})) == "bk_bearer"
    assert server.extract_api_key(Headers({"authorization": "Basic nope"})) == ""


def test_missing_key_is_refused_with_how_to_fix():
    with client() as c:
        r = c.post("/mcp", json=LIST, headers=MCP_HEADERS)
    assert r.status_code == 401
    assert r.json()["get_a_key"].startswith("mailto:hello@lightningstudios.ai")


def test_static_key_lists_tools_and_calls_one():
    with client() as c:
        h = {**MCP_HEADERS, "x-api-key": "bk_static_test_key"}
        r = c.post("/mcp", json=LIST, headers=h)
        assert r.status_code == 200
        assert len(r.json()["result"]["tools"]) == 10
        assert r.headers["ratelimit-limit"] == str(config.RATE_PER_MINUTE)
        r = c.post("/mcp", json=call("about_this_graph", {}), headers=h)
        body = r.json()["result"]
        payload = body.get("structuredContent") or json.loads(body["content"][0]["text"])
        assert payload["contact"] == "hello@lightningstudios.ai"


def test_supabase_key_is_checked_once_then_cached(monkeypatch):
    from apikeys import store

    calls = []

    async def lookup(key):
        calls.append(key)
        return "row-1" if key == "bk_good" else None

    monkeypatch.setattr(store, "configured", lambda: True)
    monkeypatch.setattr(store, "lookup_key_id", lookup)
    assert asyncio.run(server.key_identity("bk_good")) == "key:row-1"
    assert asyncio.run(server.key_identity("bk_good")) == "key:row-1"
    assert asyncio.run(server.key_identity("bk_bad")) is None
    assert asyncio.run(server.key_identity("bk_bad")) is None
    assert calls == ["bk_good", "bk_bad"]


def test_store_lookup_refuses_keys_without_the_prefix(monkeypatch):
    from apikeys import store

    monkeypatch.setattr(store, "SUPABASE_URL", "https://example.invalid")
    monkeypatch.setattr(store, "SERVICE_ROLE_KEY", "x")
    assert asyncio.run(store.lookup_key_id("ak_alexandria_style")) is None
    assert store.key_hash("bk_x") == store.key_hash("bk_x") and len(store.key_hash("bk_x")) == 64


def test_issue_makes_prefixed_random_keys():
    from apikeys import issue

    a, b = issue.new_key(), issue.new_key()
    assert a.startswith("bk_") and len(a) >= 40 and a != b


def test_rate_limit_answers_429_with_retry_after(monkeypatch):
    app = server.build_http_app()
    with TestClient(app, base_url="http://localhost") as c:
        mw = _middleware(app)
        mw.limiter = RateLimiter(per_minute=1, burst=1, daily_quota=100, max_in_flight=4)
        h = {**MCP_HEADERS, "x-api-key": "bk_static_test_key"}
        assert c.post("/mcp", json=LIST, headers=h).status_code == 200
        r = c.post("/mcp", json=LIST, headers=h)
    assert r.status_code == 429 and r.json()["error"] == "rate_limited" and int(r.headers["retry-after"]) >= 1


def test_bad_keys_are_limited_per_address():
    app = server.build_http_app()
    with TestClient(app, base_url="http://localhost") as c:
        mw = _middleware(app)
        mw.failed = FailedAuthLimiter(per_minute=1)  # capacity 5
        h = {**MCP_HEADERS, "x-api-key": "bk_wrong", "X-Real-IP": "203.0.113.9"}
        codes = [c.post("/mcp", json=LIST, headers=h).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[-1] == 429


def test_body_size_cap():
    with client() as c:
        r = c.post("/mcp", content=b"x" * (config.MAX_BODY_BYTES + 1),
                   headers={**MCP_HEADERS, "x-api-key": "bk_static_test_key"})
    assert r.status_code == 413


def test_sign_in_free_door_is_off_by_default_and_tighter_when_on(monkeypatch):
    with client() as c:
        assert c.post("/mcp", json=LIST, headers=MCP_HEADERS).status_code == 401
    monkeypatch.setattr(config, "OPEN_ACCESS", True)
    app = server.build_http_app()
    with TestClient(app, base_url="http://localhost") as c:
        mw = _middleware(app)
        mw.open_limiter = RateLimiter(per_minute=2, burst=2, daily_quota=100, max_in_flight=1)
        h = {**MCP_HEADERS, "X-Real-IP": "198.51.100.7"}
        codes = [c.post("/mcp", json=LIST, headers=h).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        # Another address has its own budget.
        assert c.post("/mcp", json=LIST, headers={**MCP_HEADERS, "X-Real-IP": "198.51.100.8"}).status_code == 200
        # A wrong key is still refused, even with the door open.
        assert c.post("/mcp", json=LIST, headers={**h, "x-api-key": "bk_wrong"}).status_code == 401
        # A good key uses the key's limits, not the open ones.
        assert c.post("/mcp", json=LIST, headers={**h, "x-api-key": "bk_static_test_key"}).status_code == 200


def test_open_identity_hides_the_address():
    ident = server.open_identity("198.51.100.7")
    assert ident.startswith("open:") and "198.51" not in ident


def test_public_routes_need_no_key():
    with client() as c:
        assert c.get("/health").json()["service"] == "buffett-legacy-kg-gateway"
        disc = c.get("/.well-known/mcp").json()
        assert disc["read_only"] is True and disc["free_form_queries"] is False
        assert disc["contact"] == "hello@lightningstudios.ai" and "not investment advice" in disc["disclaimer"]
        ready = c.get("/ready")
        assert ready.status_code == 200 and ready.json()["graph"] == "ok"
        assert "Buffett Legacy" in c.get("/docs").text
        assert c.get("/privacy").status_code == 200 and "<h1>" in c.get("/privacy").text
        assert c.get("/terms").status_code == 200
        assert c.get("/docs/nope").status_code == 404


def test_ready_fails_without_a_release(monkeypatch):
    from gateway import public_index

    public_index.set_index(public_index.PublicIndex())
    with client() as c:
        r = c.get("/ready")
    assert r.status_code == 503 and "missing" in r.json()["release"]


def test_access_log_has_no_arguments(caplog):
    caplog.set_level(logging.INFO, logger="buffett_kg.access")
    with client() as c:
        c.post("/mcp", json=call("search_ideas", {"query": "SECRETQUERYTEXT float"}),
               headers={**MCP_HEADERS, "x-api-key": "bk_static_test_key"})
    lines = [r.getMessage() for r in caplog.records if r.name == "buffett_kg.access"]
    assert any('"tool": "search_ideas"' in line for line in lines)
    assert all("SECRETQUERYTEXT" not in line and "bk_static_test_key" not in line for line in lines)


def test_tool_errors_are_clear():
    with client() as c:
        r = c.post("/mcp", json=call("search_ideas", {"query": ""}), headers={**MCP_HEADERS, "x-api-key": "bk_static_test_key"})
    result = r.json()["result"]
    assert result["isError"] is True and "[invalid_argument]" in result["content"][0]["text"]


def test_client_address_trusts_only_the_edge():
    h = Headers({"x-real-ip": "203.0.113.1", "x-forwarded-for": "1.1.1.1, 203.0.113.2"})
    assert server.client_address(h, "10.0.0.1") == "203.0.113.1"
    assert server.client_address(h, "10.0.0.1", trusted_hops=0) == "10.0.0.1"
    assert server.client_address(Headers({"x-forwarded-for": "1.1.1.1, 203.0.113.2"}), "10.0.0.1") == "203.0.113.2"


def _middleware(app):
    """The GatewayMiddleware instance inside a started app."""
    node = app.middleware_stack
    while node is not None and not isinstance(node, server.GatewayMiddleware):
        node = getattr(node, "app", None)
    assert node is not None
    return node
