import logging
import re
import uuid

from llama_index.core import PromptTemplate
from llama_index.core.llms import LLM, ChatMessage, MessageRole

from app.generation.models import GenerationResult, LLMCitedResponse, SourceReference
from app.generation.prompts import (
    get_confidence_thresholds,
    get_insufficient_answer,
    get_max_context_results,
    get_min_rrf_score,
    get_system_prompt,
    get_user_prompt_template,
)
from app.retrieval.models import RetrievalResult
from app.retrieval.session import QuerySession

logger = logging.getLogger(__name__)


class GenerationChain:
    """
    RAG generation chain. Produces a cited, structured answer from retrieved entities.

    Flow:
      1. Filter & rank results by RRF score threshold
      2. Build numbered context block (each entity = one numbered source)
      3. Call LLM with strict system prompt → structured LLMCitedResponse
      4. Validate citations: index in-range AND marker present in answer text
      5. Build GenerationResult with SourceReference objects for each valid citation
      6. Store turn in session for follow-up question support
    """

    def __init__(self, llm: LLM):
        self.llm = llm

    def generate(
        self,
        query: str,
        results: list[RetrievalResult],
        session: QuerySession,
    ) -> GenerationResult:
        # Step 1 — filter and cap context window
        context_results = self._select_context(results)

        # Step 2 — insufficient context shortcut (no LLM call)
        if not context_results:
            return self._insufficient_result(session, retrieved_count=len(results))

        # Step 3 — build numbered context block
        context_block = _build_context_block(context_results)

        # Step 4 — call LLM with structured output
        llm_response = self._call_llm(query, context_block, len(context_results), session)

        # Step 5 — validate and resolve citations
        valid_citations = _validate_citations(llm_response, context_results)

        # Step 6 — handle insufficient response from LLM
        if not llm_response.is_sufficient:
            answer = get_insufficient_answer()
            sources = []
        else:
            answer = llm_response.answer
            sources = _build_source_references(valid_citations, context_results)

        result = GenerationResult(
            answer=answer,
            is_sufficient=llm_response.is_sufficient,
            confidence=_score_to_label(llm_response.confidence_score),
            confidence_score=llm_response.confidence_score,
            confidence_reason=llm_response.confidence_reason,
            sources=sources,
            session_id=session.session_id,
            retrieved_count=len(results),
            cited_count=len(sources),
        )

        session.add_turn(query=query, answer=answer, sources=context_results)
        return result

    # ── LLM call ──────────────────────────────────────────────────────────────

    def _call_llm(
        self,
        query: str,
        context_block: str,
        result_count: int,
        session: QuerySession,
    ) -> LLMCitedResponse:
        system_prompt = get_system_prompt()
        user_template = get_user_prompt_template()

        user_content = user_template.format(
            result_count=result_count,
            context_block=context_block,
            question=query,
        )

        # Inject prior session turns for follow-up question support
        messages: list[ChatMessage] = [
            ChatMessage(role=MessageRole.SYSTEM, content=system_prompt)
        ]
        for turn in session.as_message_history():
            role = MessageRole.USER if turn["role"] == "user" else MessageRole.ASSISTANT
            messages.append(ChatMessage(role=role, content=turn["content"]))
        messages.append(ChatMessage(role=MessageRole.USER, content=user_content))

        try:
            return self.llm.structured_predict(
                output_cls=LLMCitedResponse,
                prompt=PromptTemplate("{history_and_context}"),
                history_and_context=_messages_to_str(messages),
            )
        except Exception:
            logger.exception("LLM call failed for query: %s", query)
            # Fail safe: return an insufficient response rather than crash
            return LLMCitedResponse(
                answer=get_insufficient_answer(),
                citations_used=[],
                is_sufficient=False,
                confidence_score=0.0,
                confidence_reason="LLM call failed.",
            )

    # ── Context selection ──────────────────────────────────────────────────────

    @staticmethod
    def _select_context(results: list[RetrievalResult]) -> list[RetrievalResult]:
        """Filter by min RRF score and cap at max_context_results."""
        min_score = get_min_rrf_score()
        max_results = get_max_context_results()
        eligible = [r for r in results if r.rrf_score >= min_score]
        return eligible[:max_results]

    # ── Insufficient shortcut ──────────────────────────────────────────────────

    @staticmethod
    def _insufficient_result(session: QuerySession, retrieved_count: int) -> GenerationResult:
        answer = get_insufficient_answer()
        session.add_turn(query="", answer=answer, sources=[])
        return GenerationResult(
            answer=answer,
            is_sufficient=False,
            confidence="low",
            confidence_score=0.0,
            confidence_reason="No relevant sources met the quality threshold.",
            sources=[],
            session_id=session.session_id,
            retrieved_count=retrieved_count,
            cited_count=0,
        )


# ── Pure functions ─────────────────────────────────────────────────────────────

def _build_context_block(results: list[RetrievalResult]) -> str:
    """
    Produces a numbered context block passed verbatim to the LLM.

    Format:
        [1] Source: report.pdf, pp.3-5  |  Case  |  confidence: high
        [Case]
        Case Number: C-2024-001
        Outcome: dismissed with prejudice

        [2] Source: ...
    """
    blocks = []
    for i, r in enumerate(results, start=1):
        header = (
            f"[{i}] Source: {r.citation}"
            f"  |  {r.entity_type}"
            f"  |  retrieval confidence: {r.confidence}"
        )
        blocks.append(f"{header}\n{r.text}")
    return "\n\n---\n\n".join(blocks)


def _validate_citations(
    response: LLMCitedResponse,
    context_results: list[RetrievalResult],
) -> set[int]:
    """
    Returns the set of valid 1-indexed citation numbers.

    A citation is valid if:
    - It appears in LLMCitedResponse.citations_used (LLM declared it), AND
    - Its [n] marker is present in the answer text (LLM actually used it), AND
    - The index is within range (1 ≤ n ≤ len(context_results))
    """
    max_idx = len(context_results)
    declared = {c for c in response.citations_used if 1 <= c <= max_idx}
    referenced_in_text = {int(m) for m in re.findall(r"\[(\d+)\]", response.answer)}
    valid = declared & referenced_in_text

    if invalid := declared - referenced_in_text:
        logger.debug("Citations declared but not referenced in text: %s", invalid)
    if untracked := referenced_in_text - declared:
        logger.debug("Citations in text but not declared: %s — including anyway", untracked)
        # Be inclusive: if the LLM cited it in text but forgot to declare it, still include
        valid |= {c for c in untracked if 1 <= c <= max_idx}

    return valid


def _build_source_references(
    valid_citations: set[int],
    context_results: list[RetrievalResult],
) -> list[SourceReference]:
    """Builds SourceReference objects ordered by citation index."""
    sources = []
    for idx in sorted(valid_citations):
        r = context_results[idx - 1]  # convert 1-indexed → 0-indexed
        sources.append(
            SourceReference(
                citation_index=idx,
                entity_id=r.entity_id,
                entity_type=r.entity_type,
                source_filename=r.source_filename,
                page_start=r.page_start,
                page_end=r.page_end,
                excerpt=r.text,
                retrieval_confidence=r.confidence,
                rrf_score=r.rrf_score,
            )
        )
    return sources


def _score_to_label(score: float) -> str:
    thresholds = get_confidence_thresholds()
    if score >= thresholds["high"]:
        return "high"
    if score >= thresholds["medium"]:
        return "medium"
    return "low"


def _messages_to_str(messages: list[ChatMessage]) -> str:
    """Flattens message history to a single string for PromptTemplate injection."""
    parts = []
    for msg in messages:
        role = msg.role.value if hasattr(msg.role, "value") else str(msg.role)
        parts.append(f"{role.upper()}: {msg.content}")
    return "\n\n".join(parts)
