# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""Graph data access for the guide: one interface (``GraphStore``), two backends, and
the access-mode gate (``GuideData``) every tool reads through."""

from __future__ import annotations

from typing import Optional

from buffett import config

from .base import GraphStore

_store: Optional[GraphStore] = None


def get_store() -> GraphStore:
    """The process-wide store, chosen by BUFFETT_GRAPH_BACKEND (default: neo4j when
    NEO4J_URI is set, else the JSONL artifacts in BUFFETT_ARTIFACTS_DIR)."""
    global _store
    if _store is None:
        if config.graph_backend() == "neo4j":
            from .neo4j_store import Neo4jStore

            _store = Neo4jStore()
        else:
            from .jsonl_store import JsonlStore

            directory = config.artifacts_dir()
            if not directory:
                raise RuntimeError("Set BUFFETT_ARTIFACTS_DIR (JSONL backend) or NEO4J_URI (graph backend)")
            _store = JsonlStore(directory)
    return _store


def set_store(store: Optional[GraphStore]) -> None:
    """For tests and local scripts."""
    global _store
    _store = store
