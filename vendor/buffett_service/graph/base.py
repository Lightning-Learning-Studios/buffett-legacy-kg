# Copied from Lightning Studios' private Buffett Legacy chat service by scripts/publish_public_repo.py.
# Private folder names in comments are replaced; the code is unchanged. Licence: Apache-2.0.
"""The one read interface the guide's tools use, whatever stores the graph.

Two backends implement ``GraphStore``:

* ``graph.neo4j_store.Neo4jStore``: the production graph database (spec 8.1).
* ``graph.jsonl_store.JsonlStore``: the pipeline's artifact files on disk, so the
  service runs before the graph database exists, and the tests run on a synthetic set.

A store returns full passage text. Tools never call a store directly: they go through
``graph.view.GuideData``, which is bound to one turn's access mode and decides what
text may leave the service (spec 17.3.2). Keep it that way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence, Tuple


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    kind: str = "annual_letter"
    report_year: Optional[int] = None
    url: Optional[str] = None
    source_format: str = "html"  # "pdf" or "html"; PDF links open the page (spec 17.1)
    served: bool = True


@dataclass(frozen=True)
class Passage:
    """One passage, with its full text. Private: see the module note."""

    id: str
    document_id: str
    order: int
    text: str
    section_heading: Optional[str] = None
    page_start: Optional[int] = None
    page_end: Optional[int] = None
    para_start: Optional[int] = None
    para_end: Optional[int] = None
    author: Optional[str] = None
    part: str = "body"
    start: Optional[int] = None  # offset of the passage in the cleaned document text
    end: Optional[int] = None


@dataclass(frozen=True)
class Excerpt:
    """The public excerpt of a passage (spec 17.2). Offsets count within the passage."""

    passage_id: str
    text: str
    start: Optional[int] = None
    end: Optional[int] = None
    source_url: Optional[str] = None


@dataclass
class Entity:
    """A meaning-layer or numbers-layer item (ontology v1 entities.yaml)."""

    id: str
    type: str
    label: str
    description: str = ""
    aliases: List[str] = field(default_factory=list)
    origin: str = "stated"
    evidence_refs: List[Dict[str, Any]] = field(default_factory=list)
    report_year: Optional[int] = None
    fields: Dict[str, Any] = field(default_factory=dict)
    # Originals of fields the loader's copy check blanked because they repeat letter text
    # outside a chosen excerpt: {"label"?, "description"?, "fields"?: {name: value}}. Only
    # ``GuideData`` in full mode reads them (spec 17.3.2).
    private: Dict[str, Any] = field(default_factory=dict)

    @property
    def distilled(self) -> bool:
        return self.origin == "distilled"


@dataclass
class Link:
    """A relationship (ontology v1 relationships.yaml), seen from one endpoint."""

    type: str
    source: str
    target: str
    origin: str = "stated"
    evidence_refs: List[Dict[str, Any]] = field(default_factory=list)
    reason: Optional[str] = None
    qualifiers: Dict[str, Any] = field(default_factory=dict)
    report_year: Optional[int] = None
    id: Optional[str] = None
    # Originals the copy check blanked: {"reason"?, "qualifiers"?}. Full mode only.
    private: Dict[str, Any] = field(default_factory=dict)

    @property
    def distilled(self) -> bool:
        return self.origin == "distilled"


@dataclass
class Measurement:
    """One value of a metric for a subject and period, as one document reports it
    (spec 6.3 and 17.4.6)."""

    id: str
    metric_id: str
    subject_id: str
    period: str
    value: Optional[float]
    unit: str
    reported_in_id: str
    printed_value: Optional[str] = None
    basis: Optional[str] = None
    scale: Optional[float] = None
    own_year: Optional[bool] = None
    source_passage_id: Optional[str] = None
    restates_id: Optional[str] = None


class GraphStore(Protocol):
    """Read-only access to the graph. All methods are async and never raise for a
    missing id: they return None or an empty list."""

    name: str

    async def health(self) -> Dict[str, Any]: ...

    async def get_document(self, document_id: str) -> Optional[Document]: ...

    async def get_passage(self, passage_id: str) -> Optional[Passage]: ...

    async def passages_in_document(self, document_id: str) -> List[Passage]: ...

    async def excerpt_for(self, passage_id: str) -> Optional[Excerpt]: ...

    async def summary_for(self, passage_id: str) -> Optional[str]: ...

    async def search_passages(
        self,
        query: str,
        *,
        embedding: Optional[Sequence[float]] = None,
        limit: int = 5,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        document_id: Optional[str] = None,
    ) -> List[Tuple[str, float]]:
        """Passage ids with a score, best first, by meaning and keywords. The Neo4j backend
        also follows graph hops from matching items (graph/retrieval.py)."""
        ...

    async def find_exact(self, phrase: str, *, limit: int = 10) -> List[Tuple[str, int, int]]:
        """(passage id, start, end) for each normalized exact match of ``phrase``."""
        ...

    async def get_entity(self, entity_id: str) -> Optional[Entity]: ...

    async def find_entities(self, query: str, *, types: Sequence[str] = (), limit: int = 5,
                            embedding: Optional[Sequence[float]] = None) -> List[Entity]:
        """Items whose label, aliases or description match ``query``, best first. With an
        embedding the Neo4j backend also searches item vectors and fuses the lists."""
        ...

    async def measured_metrics(self, subject_id: str) -> List[Dict[str, Any]]:
        """Metrics with values for a company: metric_id, n, first and last year."""
        ...

    async def links(
        self, entity_id: str, *, types: Sequence[str] = (), direction: str = "both", limit: int = 50
    ) -> List[Link]: ...

    async def evidence_for(self, item_id: str) -> List[Dict[str, Any]]:
        """Evidence refs ({passage_id, start, end, quote}) for an entity or link id."""
        ...

    async def measurements(
        self,
        metric_id: str,
        *,
        subject_id: Optional[str] = None,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[Measurement]: ...
