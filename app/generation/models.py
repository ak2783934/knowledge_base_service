import uuid
from typing import Literal

from pydantic import BaseModel, Field


class LLMCitedResponse(BaseModel):
    """
    The exact structured output the LLM returns.
    LlamaIndex's structured_predict enforces this schema via function calling.
    """

    answer: str = Field(
        description=(
            "Your answer to the question. Every factual claim must be followed by "
            "an inline citation marker [n] matching the source number in the context. "
            "If context is insufficient, write the exact insufficient_answer string."
        )
    )
    citations_used: list[int] = Field(
        description=(
            "1-indexed list of source numbers you actually referenced in the answer. "
            "Must match the [n] markers present in the answer text. Empty if is_sufficient=false."
        )
    )
    is_sufficient: bool = Field(
        description="True if the context contained enough information to answer the question."
    )
    confidence_score: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Your confidence that the answer is correct and complete based solely on "
            "the provided context. 0.0 = no confidence, 1.0 = fully confident."
        ),
    )
    confidence_reason: str = Field(
        description="One sentence explaining why you assigned this confidence score."
    )


class SourceReference(BaseModel):
    """A single cited source, returned to the caller with full provenance."""

    citation_index: int
    entity_id: uuid.UUID
    entity_type: str
    source_filename: str | None
    page_start: int | None
    page_end: int | None
    excerpt: str                 # the entity text shown to the LLM
    retrieval_confidence: str    # "high" | "medium" | "low" from RRF
    rrf_score: float


class GenerationResult(BaseModel):
    """The complete API-level response for a generation request."""

    answer: str
    is_sufficient: bool
    confidence: Literal["high", "medium", "low"]
    confidence_score: float      # raw 0.0–1.0 from the LLM
    confidence_reason: str
    sources: list[SourceReference]
    session_id: str
    retrieved_count: int         # total results retrieved (transparency)
    cited_count: int             # subset actually cited in the answer
