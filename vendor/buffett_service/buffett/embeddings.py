# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Query embeddings: BGE-M3 through DeepInfra, as the Howie and Virgil services do.

Returns None (never raises) when the service has no DeepInfra credential or the call
fails, so search falls back to keywords. Only the query is sent, never letter text.

Round 3 (latency): the slow tool calls waited on this call. Now

* one HTTP client per event loop is kept open, so calls reuse the connection;
* the cache key ignores case and spacing, and a question already being embedded is
  awaited, not sent twice (tools of one turn often embed the same words);
* a call that has not answered after ``HEDGE_AFTER_S`` is raced by a second one, and the
  first answer wins, within the overall ``timeout_s``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from collections import OrderedDict
from typing import Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

DEEPINFRA_URL = "https://api.deepinfra.com/v1/inference/BAAI/bge-m3"
DIMENSION = 1024
HEDGE_AFTER_S = float(os.getenv("BUFFETT_EMBED_HEDGE_S", "0.9"))
_CACHE: "OrderedDict[str, List[float]]" = OrderedDict()
_CACHE_MAX = 1024
_INFLIGHT: Dict[str, "asyncio.Future"] = {}
_CLIENTS: Dict[int, httpx.AsyncClient] = {}


def _key(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


def _client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    c = _CLIENTS.get(id(loop))
    if c is None or c.is_closed:
        for k in [k for k in _CLIENTS if k != id(loop)]:  # clients of finished loops (tests) are dropped
            _CLIENTS.pop(k, None)
        c = httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=2.0),
                              limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=120))
        _CLIENTS[id(loop)] = c
    return c


async def _call(secret: str, text: str, timeout_s: float) -> Optional[List[float]]:
    try:
        resp = await _client().post(
            DEEPINFRA_URL,
            headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
            json={"inputs": [text], "normalize": True},
            timeout=timeout_s,
        )
        resp.raise_for_status()
        vec = resp.json()["embeddings"][0]
    except Exception as exc:
        logger.warning("[embeddings] query embedding failed: %s", type(exc).__name__)
        return None
    return vec if isinstance(vec, list) and len(vec) == DIMENSION else None


async def _hedged(secret: str, text: str, timeout_s: float) -> Optional[List[float]]:
    """The first good answer of up to 2 calls, the second started after ``HEDGE_AFTER_S``
    (or at once when the first fails), all within ``timeout_s``."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    tasks = [asyncio.ensure_future(_call(secret, text, timeout_s))]
    try:
        while True:
            left = deadline - loop.time()
            if left <= 0:
                return None
            wait = min(left, HEDGE_AFTER_S) if len(tasks) == 1 else left
            done, _ = await asyncio.wait([t for t in tasks if not t.done()] or tasks, timeout=wait,
                                         return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.result() is not None:
                    return t.result()
            if len(tasks) == 1:
                tasks.append(asyncio.ensure_future(_call(secret, text, max(0.1, deadline - loop.time()))))
            elif all(t.done() for t in tasks):
                return None
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()


async def embed_query(text: str, timeout_s: float = 4.0) -> Optional[List[float]]:
    secret = os.getenv("DEEPINFRA_API_KEY")
    text = (text or "").strip()[:2000]
    if not secret or not text:
        return None
    ck = _key(text)
    if ck in _CACHE:
        _CACHE.move_to_end(ck)
        return _CACHE[ck]
    pending = _INFLIGHT.get(ck)
    if pending is not None and not pending.done() and pending.get_loop() is asyncio.get_running_loop():
        return await asyncio.shield(pending)
    fut = asyncio.ensure_future(_hedged(secret, text, timeout_s))
    _INFLIGHT[ck] = fut
    try:
        vec = await fut
    finally:
        _INFLIGHT.pop(ck, None)
    if vec is None:
        return None
    _CACHE[ck] = vec
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return vec


async def warm() -> None:
    """Open the connection at start-up so the first question does not pay for it."""
    if os.getenv("DEEPINFRA_API_KEY"):
        await embed_query("warm up")
