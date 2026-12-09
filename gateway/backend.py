"""The graph store, borrowed from the Buffett Legacy chat service.

The gateway does not have its own retrieval code. It imports the chat service's store, which does
the hybrid search (meaning vectors, keywords and names, fused by rank) and the graph hops. In the
public repository, ``vendor/buffett_service`` holds the same files, unchanged apart from a header.
``BUFFETT_SERVICE_DIR`` points elsewhere. The store returns full passage text; nothing in the
gateway passes that text on. ``gateway.view`` decides what leaves the gateway.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_CANDIDATES = (
    os.getenv("BUFFETT_SERVICE_DIR", ""),
    str(_ROOT / "vendor" / "buffett_service"),
)


def service_dir() -> str:
    for candidate in _CANDIDATES:
        if candidate and (Path(candidate) / "graph" / "neo4j_store.py").is_file():
            return candidate
    raise RuntimeError(
        "The Buffett graph store was not found. Set BUFFETT_SERVICE_DIR to the chat service folder "
        "(it holds graph/neo4j_store.py), or use the public repository, which holds vendor/buffett_service."
    )


def _ensure_path() -> None:
    path = service_dir()
    if path not in sys.path:
        sys.path.insert(0, path)


_ensure_path()

from buffett.embeddings import embed_query
from graph.base import Document, Entity, Excerpt, Link, Measurement, Passage

__all__ = ["Document", "Entity", "Excerpt", "Link", "Measurement", "Passage", "embed_query", "open_store", "service_dir"]


class ReadOnlyDriver:
    """Wraps a Neo4j driver so every session it opens is a READ session. Neo4j then refuses any
    write, whatever the query says. The gateway sends only fixed queries, so this is a second lock."""

    def __init__(self, driver: Any):
        self._driver = driver

    def session(self, **kwargs: Any) -> Any:
        import neo4j

        kwargs["default_access_mode"] = neo4j.READ_ACCESS
        return self._driver.session(**kwargs)

    async def close(self) -> None:
        await self._driver.close()


def open_store() -> Any:
    """The production store (Neo4j), with read-only sessions and a small pool (the chat service
    reads the same database). Raises when NEO4J_URI or NEO4J_PASSWORD is missing."""
    from graph.neo4j_store import Neo4jStore
    from neo4j import AsyncGraphDatabase

    uri = os.environ.get("NEO4J_URI", "")
    password = os.environ.get("NEO4J_PASSWORD", "")
    if not uri or not password:
        raise ValueError("Set NEO4J_URI and NEO4J_PASSWORD")
    user = os.getenv("NEO4J_USER") or os.getenv("NEO4J_USERNAME") or "neo4j"
    pool = max(1, int(os.getenv("GATEWAY_NEO4J_MAX_POOL", "6") or 6))
    driver = AsyncGraphDatabase.driver(
        uri, auth=(user, password), max_connection_lifetime=200, max_connection_pool_size=pool,
        connection_acquisition_timeout=5,
    )
    return Neo4jStore(driver=ReadOnlyDriver(driver))
