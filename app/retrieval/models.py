import uuid
from dataclasses import dataclass, field


@dataclass
class SearchQuery:
    text: str
    domain_name: str
    entity_type: str | None = None          # e.g. "Note", "Case"
    parent_entity_id: uuid.UUID | None = None  # scoped query anchor
    top_k: int = 10
    metadata_filters: dict = field(default_factory=dict)  # future: date ranges, etc.


@dataclass
class RetrievalResult:
    entity_id: uuid.UUID
    entity_type: str
    text: str                               # serialized entity data shown in answer
    source_file_id: uuid.UUID | None
    source_filename: str | None
    page_start: int | None
    page_end: int | None
    rrf_score: float                        # raw RRF score
    confidence: str                         # "high" | "medium" | "low"
    confidence_reason: str                  # "semantic + keyword" | "semantic only" | "keyword only"
    in_semantic: bool = False
    in_lexical: bool = False

    @property
    def citation(self) -> str:
        """Formatted citation string for inclusion in LLM prompts."""
        parts = [self.source_filename or "Unknown file"]
        if self.page_start is not None:
            page_range = (
                f"p.{self.page_start}"
                if self.page_start == self.page_end
                else f"pp.{self.page_start}–{self.page_end}"
            )
            parts.append(page_range)
        return ", ".join(parts)
