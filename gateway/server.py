"""MCP server for the Buffett Legacy Open Knowledge Graph: public, read-only, bounded.

Same shape as the Alexandria Open KG gateway: Streamable HTTP (stateless, JSON answers), keys in
``x-api-key`` or a Bearer token, per-key limits in memory, one JSON access-log line per request with
no arguments, and ``/health``, ``/ready``, ``/.well-known/mcp``, ``/llms.txt`` and ``/docs``. Like
Yochai's plugin server it can also run with no sign-in (``GATEWAY_OPEN_ACCESS``), with tighter
limits per address, and it caps the text in every answer.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import sys
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from . import config, docs, public_index, tools
from .ratelimit import FailedAuthLimiter, Limits, LookupBudget, RateLimiter, parse_overrides

access_log = logging.getLogger("buffett_kg.access")
logger = logging.getLogger("buffett_kg")

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

INSTRUCTIONS = (
    "Read-only access to the Buffett Legacy Open Knowledge Graph: a map of how Warren Buffett thought, built "
    "from his letters to Berkshire Hathaway shareholders (the annual letters from 1977 to 2024, and later "
    "messages). It links his ideas, lessons, cases, "
    "sayings, people and companies, and the numbers the letters report. The letters are the evidence; the "
    "subject is what people can learn from his thinking. Start with search_ideas, cases_and_lessons or "
    "list_themes; open results with get_item; use trace_idea to see how a view changed; use "
    "find_where_he_wrote to point to the letters. Labels and summaries are ours, not his words. Quote him only "
    "from an excerpt that find_where_he_wrote returns, and cite the letter, section and paragraph. Sayings come "
    "as pointers: read the words in the letter. "
    f"{config.DISCLAIMER} Contact: {config.CONTACT}. Credit: {config.ATTRIBUTION} (CC BY 4.0)."
)

# --- the store ------------------------------------------------------------------------------------

_store: Any = None


def get_store() -> Any:
    global _store
    if _store is None:
        from .backend import open_store

        _store = open_store()
    return _store


def set_store(store: Any) -> None:
    """For tests and local scripts."""
    global _store
    _store = store


class Unavailable(Exception):
    pass


def _key_of(ctx: Context | None) -> str:
    try:
        request = ctx.request_context.request if ctx else None
    except (ValueError, AttributeError, LookupError):
        request = None
    if request is None:
        return "stdio"
    try:
        return getattr(request.state, "key_id", None) or "anonymous"
    except AttributeError:
        return "anonymous"


def _log(event: str, **fields: Any) -> None:
    access_log.info(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **fields}))


async def _run(name: str, ctx: Context | None, make) -> dict[str, Any]:
    """Run one tool under the time limit: map failures to clear tool errors and log one line.
    Never logs arguments or answers."""
    started = time.perf_counter()
    status, code = "ok", None
    try:
        try:
            store = get_store()
        except (RuntimeError, ValueError) as error:
            raise Unavailable from error
        async with asyncio.timeout(config.TOOL_TIMEOUT_SECONDS):
            return await make(store)
    except ValueError as error:
        status, code = "refused", "invalid_argument"
        raise ToolError(f"[invalid_argument] {error}") from None
    except TimeoutError:
        status, code = "error", "timeout"
        raise ToolError("[timeout] The graph took too long. Narrow the question or lower the limit.") from None
    except Unavailable:
        status, code = "error", "unavailable"
        raise ToolError("[unavailable] The graph is not connected. Try again shortly.") from None
    except Exception as error:  # noqa: BLE001 - a driver or network failure must not leak details
        status, code = "error", type(error).__name__
        logger.warning("tool %s failed: %s", name, type(error).__name__)
        raise ToolError("[unavailable] The graph could not answer this request. Try again shortly.") from None
    finally:
        _log("tool", tool=name, key=_key_of(ctx), status=status, code=code, ms=int((time.perf_counter() - started) * 1000))


Limit = Annotated[int | None, Field(description="How many results. Default 6, maximum 12 (some tools allow more).")]
YearFrom = Annotated[int | None, Field(description="Optional. First letter year, for example 1987.")]
YearTo = Annotated[int | None, Field(description="Optional. Last letter year.")]


def build_mcp() -> FastMCP:
    hosts = list(config.ALLOWED_HOSTS)
    public_host = config.PUBLIC_URL.split("://", 1)[-1].split("/", 1)[0]
    if public_host and public_host not in hosts:
        hosts.append(public_host)
    server = FastMCP(
        "buffett-legacy-kg",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=config.ALLOWED_ORIGINS,
        ),
    )
    tool = lambda title: server.tool(title=title, annotations=READ_ONLY)

    @tool("Search his ideas and lessons")
    async def search_ideas(
        ctx: Context,
        query: Annotated[str, Field(description="A question or topic, for example 'how to judge a manager'.")],
        types: Annotated[list[str] | None, Field(description="Optional. Item types to keep, for example "
                                                             "['Teaching', 'Concept']. Default: every idea type.")] = None,
        limit: Limit = None,
    ) -> dict[str, Any]:
        """Use this first. Finds ideas, lessons, claims, practices and cases by meaning, names and keywords.
        Returns each item's id, type, our own label and summary, and its year. Open one with get_item."""
        return await _run("search_ideas", ctx, lambda s: tools.search_ideas(s, query, types, limit))

    @tool("Open an item with its neighbours")
    async def get_item(
        ctx: Context,
        item_id: Annotated[str, Field(description="An id from another tool, for example 'concept:book-value'.")],
        limit: Limit = None,
    ) -> dict[str, Any]:
        """Opens one item: our label and summary, its theme, pointers to its best evidence in the letters,
        and its neighbours grouped by link type (examples, grounds, contrasts, changes and more)."""
        return await _run("get_item", ctx, lambda s: tools.get_item(s, item_id, limit))

    @tool("List themes and principles")
    async def list_themes(
        ctx: Context,
        theme: Annotated[str | None, Field(description="Optional. A theme or principle id or name. Without it, "
                                                       "the top themes are listed.")] = None,
        limit: Limit = None,
    ) -> dict[str, Any]:
        """The browse tree: the top themes of his thinking, then each theme's principles with example items.
        Use it to give a reader an overview or a reading path."""
        return await _run("list_themes", ctx, lambda s: tools.list_themes(s, theme, limit))

    @tool("Trace how an idea changed over time")
    async def trace_idea(
        ctx: Context,
        topic: Annotated[str, Field(description="An idea or view, for example 'share buybacks'.")],
        year_from: YearFrom = None,
        year_to: YearTo = None,
    ) -> dict[str, Any]:
        """How a view developed across the letters: the idea's timeline, oldest first, with the graph's label
        for each change (repeated, qualified, revised, outcome reported), and claims linked by those changes.
        Each step points to its letter."""
        return await _run("trace_idea", ctx, lambda s: tools.trace_idea(s, topic, year_from, year_to))

    @tool("Find sayings")
    async def find_sayings(
        ctx: Context,
        query: Annotated[str, Field(description="Words from a saying or its subject, for example 'Noah's ark'.")],
        speaker: Annotated[str | None, Field(description="Optional. Keep sayings by this speaker.")] = None,
        limit: Limit = None,
    ) -> dict[str, Any]:
        """Sayings and maxims as pointers: our label, the true speaker, and every place the letters use it.
        The wording is not served; open a pointer's source_url to read it."""
        return await _run("find_sayings", ctx, lambda s: tools.find_sayings(s, query, speaker, limit))

    @tool("Cases and what he learned")
    async def cases_and_lessons(
        ctx: Context,
        query: Annotated[str, Field(description="A situation or decision, for example 'buying a weak business cheaply'.")],
        limit: Limit = None,
    ) -> dict[str, Any]:
        """Cases (things that happened) with the lessons the graph links them to, and lessons with the cases
        that show them. Each comes with a pointer to the letter."""
        return await _run("cases_and_lessons", ctx, lambda s: tools.cases_and_lessons(s, query, limit))

    @tool("People and companies")
    async def people_and_companies(
        ctx: Context,
        name: Annotated[str, Field(description="A person or company, for example 'Charlie Munger' or 'GEICO'.")],
        limit: Limit = None,
    ) -> dict[str, Any]:
        """A person or company: roles, stakes and cases by year, and, for a company, which numbers the letters
        report for it."""
        return await _run("people_and_companies", ctx, lambda s: tools.people_and_companies(s, name, limit))

    @tool("Numbers for a company and year")
    async def company_numbers(
        ctx: Context,
        company: Annotated[str | None, Field(description="Optional. A company name or id. Default: Berkshire Hathaway.")] = None,
        metric: Annotated[str | None, Field(description="Optional. A metric, for example 'float' or 'book value per "
                                                        "share'. Without it, the metrics are listed.")] = None,
        year_from: YearFrom = None,
        year_to: YearTo = None,
        limit: Annotated[int | None, Field(description="How many values. Default 50, maximum 60.")] = None,
    ) -> dict[str, Any]:
        """Measurements the letters report: each value with its period, the letter that reports it and the
        table cell it comes from, and whether a later letter restated it."""
        return await _run("company_numbers", ctx,
                          lambda s: tools.company_numbers(s, company, metric, year_from, year_to, limit))

    @tool("Find where he wrote about something")
    async def find_where_he_wrote(
        ctx: Context,
        query: Annotated[str, Field(description="A topic or question.")],
        year_from: YearFrom = None,
        year_to: YearTo = None,
        document: Annotated[str | None, Field(description="Optional. One letter, for example 'letter-1987'.")] = None,
        limit: Annotated[int | None, Field(description="How many places. Default 6, maximum 8.")] = None,
    ) -> dict[str, Any]:
        """Points to the places in the letters that discuss a topic: letter, year, section heading, paragraph,
        page and link. Where the public excerpt table holds one, it adds that excerpt (at most 90 words)."""
        return await _run("find_where_he_wrote", ctx,
                          lambda s: tools.find_where_he_wrote(s, query, year_from, year_to, document, limit))

    @tool("About this graph")
    async def about_this_graph(ctx: Context) -> dict[str, Any]:
        """The release and build, counts by type, the rules the gateway keeps, the limits, the licence and the
        contact address."""
        return await _run("about_this_graph", ctx, lambda s: tools.about_this_graph(s))

    for name, (_path, summary) in docs.DOCS.items():
        _add_doc_resource(server, name, summary)

    @server.prompt(title="Learn from a decision")
    def learn_from_a_decision(situation: str) -> str:
        """Find the lessons and cases that bear on a decision."""
        return (
            f"Use the buffett-legacy-kg tools to help with this situation: {situation}\n"
            "1. cases_and_lessons for the situation; pick the two closest lessons and their cases.\n"
            "2. get_item on each lesson for its evidence pointers and neighbours.\n"
            "3. Say what transfers to the situation and what differs. Label your own analogies as yours.\n"
            "4. Point to each letter by year, section and paragraph. This is not investment advice."
        )

    @server.prompt(title="Trace how his view changed")
    def trace_a_view(idea: str) -> str:
        """Tell how a view developed across the letters."""
        return (
            f"Use the buffett-legacy-kg tools to trace: {idea}\n"
            "1. trace_idea for the idea. 2. Tell the steps oldest first, naming a change only where the graph "
            "labels one. 3. For the earliest and latest step, find_where_he_wrote with that year to point to "
            "the letter. Quote only words inside an excerpt."
        )

    return server


def _add_doc_resource(server: FastMCP, name: str, summary: str) -> None:
    mime = "text/plain" if name == "llms" else "text/markdown"

    @server.resource(f"buffett-legacy://docs/{name}", name=f"docs-{name}", description=summary, mime_type=mime)
    def _doc() -> str:
        return docs.read(name) or f"The {name} document is not packaged with this deployment."


mcp = build_mcp()


# --- HTTP: keys, the sign-in-free door, limits, public routes ----------------------------------------

def extract_api_key(headers) -> str:
    provided = headers.get("x-api-key", "").strip()
    authorization = headers.get("authorization", "")
    if not provided and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    return provided


_key_cache: dict[str, tuple[str, float]] = {}
_bad_key_cache: dict[str, float] = {}


def known_identity(provided: str) -> tuple[bool, str | None]:
    """(True, id or None) when the answer is known without asking the key store; (False, None)
    when only a store lookup can tell."""
    if not provided:
        return True, None
    digest = hashlib.sha256(provided.encode()).hexdigest()
    if any(secrets.compare_digest(provided, candidate) for candidate in config.API_KEYS):
        return True, f"static:{digest[:12]}"
    now = time.monotonic()
    cached = _key_cache.get(digest)
    if cached and cached[1] > now:
        return True, cached[0]
    if _bad_key_cache.get(digest, 0) > now:
        return True, None
    from apikeys import store

    if not store.configured():
        return True, None
    return False, None


async def key_identity(provided: str) -> str | None:
    """A stable, non-secret id for a valid key (for limits and logs), or None. Fails closed."""
    known, identity = known_identity(provided)
    if known:
        return identity
    from apikeys import store

    digest = hashlib.sha256(provided.encode()).hexdigest()
    now = time.monotonic()
    key_id = await store.lookup_key_id(provided)
    if key_id:
        if len(_key_cache) > 10_000:
            _key_cache.clear()
        _key_cache[digest] = (f"key:{key_id}", now + config.KEY_CACHE_SECONDS)
        return f"key:{key_id}"
    if len(_bad_key_cache) > 10_000:
        _bad_key_cache.clear()
    _bad_key_cache[digest] = now + 30
    return None


# A salt that lives only in memory: an open caller's id cannot be turned back into an address.
_OPEN_SALT = secrets.token_bytes(16)


def open_identity(address: str) -> str:
    return "open:" + hashlib.sha256(_OPEN_SALT + address.encode()).hexdigest()[:16]


def discovery_document() -> dict[str, Any]:
    base = config.PUBLIC_URL
    return {
        "schema_version": "1.1",
        "name": "buffett-legacy-kg",
        "title": "Buffett Legacy Open Knowledge Graph",
        "description": "Read-only MCP access to a map of how Warren Buffett thought, built from his shareholder letters.",
        "version": config.GATEWAY_VERSION,
        "read_only": True,
        "mcp": {
            "transport": "streamable_http",
            "endpoint": f"{base}/mcp",
            "stateless": True,
            "authentication": {
                "required": config.REQUIRE_API_KEY and not config.OPEN_ACCESS,
                "sign_in_free": config.OPEN_ACCESS,
                "schemes": [
                    {"type": "api_key", "location": "header", "name": "x-api-key"},
                    {"type": "http", "scheme": "bearer"},
                ],
                "get_a_key": config.ACCESS_PAGE_URL,
            },
            "tool_catalog_method": "tools/list",
        },
        "recommended_start_tools": ["search_ideas", "cases_and_lessons", "list_themes"],
        "free_form_queries": False,
        "limits": {
            "requests_per_minute": config.RATE_PER_MINUTE,
            "burst": config.RATE_BURST,
            "requests_per_day": config.DAILY_QUOTA,
            "concurrent_requests": config.MAX_IN_FLIGHT,
            "answer_characters": config.ANSWER_MAX_CHARS,
            "excerpt_words": config.EXCERPT_MAX_WORDS,
            "sign_in_free": {"requests_per_minute": config.OPEN_RATE_PER_MINUTE,
                             "requests_per_day": config.OPEN_DAILY_QUOTA} if config.OPEN_ACCESS else None,
        },
        "documentation": {
            "index": f"{base}/docs",
            "quickstart": f"{base}/docs/quickstart",
            "tools": f"{base}/docs/tools",
            "cookbook": f"{base}/docs/cookbook",
            "llms_txt": f"{base}/llms.txt",
            "privacy": f"{base}/privacy",
            "terms": f"{base}/terms",
        },
        "license": {
            "data": config.DATA_LICENSE, "url": config.DATA_LICENSE_URL, "attribution": config.ATTRIBUTION,
            "credit_line": config.CREDIT_LINE, "code": "Apache-2.0",
        },
        "disclaimer": config.DISCLAIMER,
        "contact": config.CONTACT,
        "safety": {"writes_allowed": False, "letter_text": "public excerpts only, at most 90 words each",
                   "user_data_exposed": False},
    }


async def readiness() -> tuple[bool, dict[str, Any]]:
    checks: dict[str, Any] = {}
    idx = public_index.get()
    checks["release"] = idx.release if idx.items else "missing (no release data)"
    ok = bool(idx.items)
    try:
        health = await get_store().health()
        checks["graph"] = "ok" if health.get("ok") and health.get("passages") else "unreachable or empty"
        ok = ok and checks["graph"] == "ok"
    except Exception as error:  # noqa: BLE001
        checks["graph"] = f"unreachable ({type(error).__name__})"
        ok = False
    return ok, checks


@asynccontextmanager
async def gateway_lifespan(_app):
    public_index.get()  # load the release once, before the first caller
    try:
        yield {}
    finally:
        if _store is not None and hasattr(_store, "close"):
            try:
                await _store.close()
            except Exception:
                logger.debug("store close failed", exc_info=True)


def _valid_ip(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text or len(text) > 64:
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


def client_address(headers, peer: str | None, trusted_hops: int | None = None) -> str:
    """The caller's address, from values the caller cannot choose (the Alexandria gateway's rule).

    Railway's edge sets X-Real-IP and replaces any copy the caller sent. With ``trusted_hops`` 0, no
    header is trusted and the socket peer is used. Otherwise X-Real-IP, then X-Forwarded-For read
    from the right, then the socket peer."""
    hops = config.TRUSTED_PROXY_HOPS if trusted_hops is None else trusted_hops
    fallback = _valid_ip(peer) or (peer or "unknown")
    if hops <= 0:
        return fallback
    real = _valid_ip(headers.get("x-real-ip"))
    if real:
        return real
    entries = [e.strip() for e in ",".join(headers.getlist("x-forwarded-for")).split(",") if e.strip()]
    if len(entries) >= hops:
        return _valid_ip(entries[-hops]) or fallback
    return fallback


class ClientDisconnected(Exception):
    """The client went away before its request body arrived."""


async def read_capped_body(receive, limit: int) -> bytes | None:
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise ClientDisconnected
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


def replay_body(body: bytes, receive):
    sent = False

    async def replay():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


_PUBLIC_PATHS = {"", "/health", "/ready", "/.well-known/mcp", "/llms.txt", "/llms-full.txt", "/docs", "/privacy", "/terms"}


class GatewayMiddleware:
    """Keys, the sign-in-free door, limits, body size and the access log for /mcp."""

    def __init__(self, app, limiter: RateLimiter, failed: FailedAuthLimiter, lookups: LookupBudget | None = None,
                 open_limiter: RateLimiter | None = None):
        self.app = app
        self.limiter = limiter
        self.failed = failed
        self.lookups = lookups or LookupBudget(config.KEY_LOOKUPS_PER_SECOND)
        self.open_limiter = open_limiter or RateLimiter(
            per_minute=config.OPEN_RATE_PER_MINUTE, burst=config.OPEN_RATE_BURST,
            daily_quota=config.OPEN_DAILY_QUOTA, max_in_flight=config.OPEN_MAX_IN_FLIGHT)
        self.open_in_flight = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "").rstrip("/")
        if path in _PUBLIC_PATHS or path.startswith("/docs/") or not path.endswith("/mcp"):
            return await self.app(scope, receive, send)
        from starlette.datastructures import Headers
        from starlette.responses import JSONResponse

        started = time.perf_counter()
        headers = Headers(scope=scope)
        length = headers.get("content-length")
        too_large = JSONResponse({"error": "request body too large"}, status_code=413)
        if length and length.isdigit() and int(length) > config.MAX_BODY_BYTES:
            return await too_large(scope, receive, send)
        try:
            body = await read_capped_body(receive, config.MAX_BODY_BYTES)
        except ClientDisconnected:
            return None
        if body is None:
            return await too_large(scope, receive, send)
        receive = replay_body(body, receive)
        address = client_address(headers, (scope.get("client") or (None,))[0])
        provided = extract_api_key(headers)
        key_id, limiter, is_open = "anonymous", self.limiter, False
        if not provided and config.OPEN_ACCESS:
            key_id, limiter, is_open = open_identity(address), self.open_limiter, True
            if self.open_in_flight >= config.OPEN_TOTAL_IN_FLIGHT:
                _log("http", path=path, key=key_id, status=503, reason="open_busy", ms=0)
                return await JSONResponse(
                    {"error": "busy", "message": "Many people are using the sign-in-free door. Try again in a few seconds.",
                     "retry_after_seconds": 5}, status_code=503, headers={"Retry-After": "5"})(scope, receive, send)
        elif config.REQUIRE_API_KEY or provided:
            known, identity = known_identity(provided)
            key_id = identity or ""
            if not key_id:
                too_many = JSONResponse(
                    {"error": "too many requests without a valid key"}, status_code=429, headers={"Retry-After": "60"})
                if self.failed.blocked(address):
                    return await too_many(scope, receive, send)
                if not known:
                    if not self.lookups.take():
                        _log("http", path=path, key=None, status=429, reason="key_check_busy", ms=0)
                        return await JSONResponse(
                            {"error": "key_check_busy", "message": "Too many new keys are being checked. Retry shortly.",
                             "retry_after_seconds": 1}, status_code=429, headers={"Retry-After": "1"})(scope, receive, send)
                    key_id = await key_identity(provided) or ""
            if not key_id:
                if not self.failed.allow(address):
                    return await JSONResponse(
                        {"error": "too many requests without a valid key"}, status_code=429,
                        headers={"Retry-After": "60"})(scope, receive, send)
                _log("http", path=path, key=None, status=401, ms=int((time.perf_counter() - started) * 1000))
                return await JSONResponse(
                    {"error": "invalid or missing API key",
                     "how_to_fix": "Send your key in the x-api-key header (or as a Bearer token).",
                     "get_a_key": config.ACCESS_PAGE_URL, "docs": f"{config.PUBLIC_URL}/docs/quickstart"},
                    status_code=401)(scope, receive, send)
        decision = limiter.acquire(key_id)
        limit_headers = {
            "RateLimit-Limit": str(decision.limit_per_minute),
            "RateLimit-Remaining": str(max(0, decision.remaining)),
            "X-Daily-Remaining": str(max(0, decision.daily_remaining)),
        }
        if not decision.allowed:
            retry = max(1, int(decision.retry_after + 0.999))
            _log("http", path=path, key=key_id, status=429, reason=decision.reason, ms=0)
            lim = limiter.limits_for(key_id)
            who = "this network address" if is_open else "this key"
            messages = {
                "rate_limited": f"Rate limit: {lim.per_minute} requests a minute for {who}.",
                "daily_quota": f"Daily quota: {lim.daily_quota} requests a day for {who} (resets at 00:00 UTC).",
                "too_many_in_flight": f"At most {lim.max_in_flight} requests at once for {who}.",
            }
            return await JSONResponse(
                {"error": decision.reason, "message": messages.get(decision.reason or "", ""), "retry_after_seconds": retry},
                status_code=429, headers={**limit_headers, "Retry-After": str(retry)})(scope, receive, send)
        scope.setdefault("state", {})["key_id"] = key_id
        status_holder = {"status": 0}

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                extra = [(k.lower().encode(), v.encode()) for k, v in limit_headers.items()]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        if is_open:
            self.open_in_flight += 1
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            if is_open:
                self.open_in_flight -= 1
            limiter.release(key_id)
            _log("http", path=path, key=key_id, status=status_holder["status"], ms=int((time.perf_counter() - started) * 1000))


def build_http_app(server: FastMCP | None = None):
    from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse

    target = server or build_mcp()  # a FastMCP session manager runs only once: one server per app
    http_app = target.streamable_http_app()

    async def health(_request):
        return JSONResponse({"status": "ok", "service": "buffett-legacy-kg-gateway", "version": config.GATEWAY_VERSION})

    async def ready(_request):
        ok, checks = await readiness()
        return JSONResponse({"ready": ok, **checks}, status_code=200 if ok else 503)

    async def discovery(_request):
        return JSONResponse(discovery_document(), headers={"Cache-Control": "public, max-age=300"})

    async def llms_txt(_request):
        return PlainTextResponse(docs.read("llms") or "", headers={"Cache-Control": "public, max-age=300"})

    async def llms_full(_request):
        return PlainTextResponse(docs.llms_full(), headers={"Cache-Control": "public, max-age=300"})

    async def docs_index(_request):
        return PlainTextResponse(docs.index_markdown(config.PUBLIC_URL), media_type="text/markdown")

    async def doc(request):
        text = docs.read(request.path_params["name"])
        if text is None:
            return JSONResponse({"error": "no such document", "index": f"{config.PUBLIC_URL}/docs"}, status_code=404)
        media = "text/plain" if request.path_params["name"] == "llms" else "text/markdown"
        return PlainTextResponse(text, media_type=media, headers={"Cache-Control": "public, max-age=300"})

    def page(name: str):
        async def endpoint(_request):
            body = docs.page_html(name)
            if body is None:
                return PlainTextResponse("Not found", status_code=404)
            return HTMLResponse(body, headers={"Cache-Control": "public, max-age=600"})
        return endpoint

    for path, endpoint in (
        ("/", health), ("/health", health), ("/ready", ready), ("/.well-known/mcp", discovery),
        ("/llms.txt", llms_txt), ("/llms-full.txt", llms_full), ("/docs", docs_index), ("/docs/{name}", doc),
        ("/privacy", page("privacy")), ("/terms", page("terms")),
    ):
        http_app.add_route(path, endpoint, methods=["GET"])

    inner = http_app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with inner(app), gateway_lifespan(app):
            yield

    http_app.router.lifespan_context = lifespan
    default = Limits(config.RATE_PER_MINUTE, config.RATE_BURST, config.DAILY_QUOTA, config.MAX_IN_FLIGHT)
    limiter = RateLimiter(
        per_minute=default.per_minute, burst=default.burst, daily_quota=default.daily_quota,
        max_in_flight=default.max_in_flight, overrides=parse_overrides(config.KEY_LIMITS, default),
    )
    http_app.add_middleware(GatewayMiddleware, limiter=limiter, failed=FailedAuthLimiter(config.FAILED_AUTH_PER_MINUTE))
    return http_app


def _configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)  # Railway shows stderr lines as errors
    handler.setFormatter(logging.Formatter("%(message)s"))
    access_log.handlers[:] = [handler]
    access_log.setLevel(logging.INFO)
    access_log.propagate = False
    general = logging.StreamHandler(sys.stdout)
    general.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    logger.handlers[:] = [general]
    logger.setLevel(logging.INFO)
    logger.propagate = False


def main():
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        logging.basicConfig(level=logging.WARNING, stream=sys.stderr)  # stdout carries the protocol
        mcp.run()
    else:
        import uvicorn

        _configure_logging()
        uvicorn.run(build_http_app(), host=config.HOST, port=config.PORT, access_log=False)


app = None


def get_app():
    global app
    if app is None:
        _configure_logging()
        app = build_http_app()
    return app


if __name__ == "__main__":
    main()
