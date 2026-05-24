import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.generation.chain import (
    GenerationChain,
    _build_context_block,
    _build_source_references,
    _score_to_label,
    _validate_citations,
)
from app.generation.models import LLMCitedResponse, GenerationResult
from app.retrieval.models import RetrievalResult
from app.retrieval.session import QuerySession


# ── Fixtures ───────────────────────────────────────────────────────────────────

def _make_result(
    text: str = "Case Number: C-001\nOutcome: dismissed",
    confidence: str = "high",
    rrf_score: float = 0.030,
    page_start: int = 3,
    page_end: int = 5,
) -> RetrievalResult:
    return RetrievalResult(
        entity_id=uuid.uuid4(),
        entity_type="Case",
        text=text,
        source_file_id=uuid.uuid4(),
        source_filename="filing.pdf",
        page_start=page_start,
        page_end=page_end,
        rrf_score=rrf_score,
        confidence=confidence,
        confidence_reason="semantic + keyword",
        in_semantic=True,
        in_lexical=True,
    )


def _make_session() -> QuerySession:
    return QuerySession(session_id=str(uuid.uuid4()), domain_name="legal")


def _make_llm_response(
    answer: str = "The case was dismissed. [1]",
    citations_used: list[int] = None,
    is_sufficient: bool = True,
    confidence_score: float = 0.85,
    confidence_reason: str = "Well-supported by source [1].",
) -> LLMCitedResponse:
    return LLMCitedResponse(
        answer=answer,
        citations_used=citations_used if citations_used is not None else [1],
        is_sufficient=is_sufficient,
        confidence_score=confidence_score,
        confidence_reason=confidence_reason,
    )


# ── Context block builder ──────────────────────────────────────────────────────

def test_context_block_numbers_sources_from_one():
    results = [_make_result("Entity A"), _make_result("Entity B")]
    block = _build_context_block(results)
    assert "[1]" in block
    assert "[2]" in block
    assert "Entity A" in block
    assert "Entity B" in block


def test_context_block_includes_citation_metadata():
    r = _make_result()
    r.source_filename = "report.pdf"
    block = _build_context_block([r])
    assert "report.pdf" in block
    assert "Case" in block


# ── Citation validation ────────────────────────────────────────────────────────

def test_validate_citations_requires_both_declared_and_in_text():
    results = [_make_result(), _make_result()]
    response = _make_llm_response(
        answer="Fact one [1]. Fact two [2].",
        citations_used=[1, 2],
    )
    valid = _validate_citations(response, results)
    assert valid == {1, 2}


def test_validate_citations_rejects_out_of_range_index():
    results = [_make_result()]          # only 1 source
    response = _make_llm_response(
        answer="Some claim [1] and [5].",  # [5] doesn't exist
        citations_used=[1, 5],
    )
    valid = _validate_citations(response, results)
    assert 5 not in valid
    assert 1 in valid


def test_validate_citations_includes_text_refs_not_in_declared():
    """LLM put [2] in the text but forgot to add 2 to citations_used — still include it."""
    results = [_make_result(), _make_result()]
    response = _make_llm_response(
        answer="Claim [1] and also [2].",
        citations_used=[1],             # forgot to declare [2]
    )
    valid = _validate_citations(response, results)
    assert 2 in valid


def test_validate_citations_empty_when_no_markers_in_text():
    results = [_make_result()]
    response = _make_llm_response(
        answer="The case was dismissed.",   # no [n] markers at all
        citations_used=[1],
    )
    valid = _validate_citations(response, results)
    assert 1 not in valid  # declared but not actually referenced in text


def test_validate_citations_empty_for_insufficient_response():
    results = [_make_result()]
    response = _make_llm_response(
        answer="I don't have enough information.",
        citations_used=[],
        is_sufficient=False,
    )
    valid = _validate_citations(response, results)
    assert valid == set()


# ── Source reference builder ───────────────────────────────────────────────────

def test_build_source_references_maps_index_to_result():
    r1 = _make_result("Entity A")
    r2 = _make_result("Entity B")
    refs = _build_source_references({1, 2}, [r1, r2])
    assert len(refs) == 2
    assert refs[0].citation_index == 1
    assert refs[1].citation_index == 2


def test_build_source_references_ordered_by_index():
    results = [_make_result() for _ in range(3)]
    refs = _build_source_references({3, 1}, results)
    assert [r.citation_index for r in refs] == [1, 3]


def test_build_source_references_includes_full_provenance():
    r = _make_result()
    r.source_filename = "court.pdf"
    r.page_start = 7
    r.page_end = 9
    refs = _build_source_references({1}, [r])
    assert refs[0].source_filename == "court.pdf"
    assert refs[0].page_start == 7
    assert refs[0].page_end == 9
    assert refs[0].excerpt == r.text


# ── Confidence label mapping ───────────────────────────────────────────────────

def test_confidence_label_high():
    assert _score_to_label(0.90) == "high"


def test_confidence_label_medium():
    assert _score_to_label(0.55) == "medium"


def test_confidence_label_low():
    assert _score_to_label(0.20) == "low"


def test_confidence_label_boundary_exact_high():
    assert _score_to_label(0.75) == "high"


# ── GenerationChain end-to-end (LLM mocked) ───────────────────────────────────

def _make_chain_with_mock_llm(llm_response: LLMCitedResponse) -> GenerationChain:
    llm = MagicMock()
    llm.structured_predict.return_value = llm_response
    return GenerationChain(llm)


def test_chain_returns_generation_result():
    chain = _make_chain_with_mock_llm(_make_llm_response())
    result = chain.generate(
        query="What happened to case C-001?",
        results=[_make_result()],
        session=_make_session(),
    )
    assert isinstance(result, GenerationResult)


def test_chain_cited_count_matches_valid_citations():
    chain = _make_chain_with_mock_llm(
        _make_llm_response(answer="Dismissed [1].", citations_used=[1])
    )
    result = chain.generate("Query", [_make_result()], _make_session())
    assert result.cited_count == 1
    assert result.retrieved_count == 1


def test_chain_insufficient_when_no_results_pass_threshold():
    chain = _make_chain_with_mock_llm(_make_llm_response())
    # All results below min_rrf_score → no context → insufficient
    low_score_result = _make_result(rrf_score=0.0001)
    result = chain.generate("Query", [low_score_result], _make_session())
    assert result.is_sufficient is False
    assert result.confidence == "low"
    assert result.sources == []


def test_chain_insufficient_when_llm_says_so():
    chain = _make_chain_with_mock_llm(
        _make_llm_response(
            answer="I don't have enough information in the available documents to answer this question.",
            citations_used=[],
            is_sufficient=False,
            confidence_score=0.0,
        )
    )
    result = chain.generate("What is the outcome?", [_make_result()], _make_session())
    assert result.is_sufficient is False
    assert result.cited_count == 0


def test_chain_adds_turn_to_session():
    chain = _make_chain_with_mock_llm(_make_llm_response())
    session = _make_session()
    chain.generate("Question?", [_make_result()], session)
    assert len(session.turns) == 1


def test_chain_injects_prior_session_turns_into_llm():
    chain = _make_chain_with_mock_llm(_make_llm_response())
    session = _make_session()
    session.add_turn("Prior Q?", "Prior A.", [])

    chain.generate("Follow-up?", [_make_result()], session)

    call_args = chain.llm.structured_predict.call_args
    prompt_str = call_args[1].get("history_and_context", "") or str(call_args)
    assert "Prior Q?" in prompt_str


def test_chain_confidence_label_derived_from_score():
    chain = _make_chain_with_mock_llm(
        _make_llm_response(confidence_score=0.90)
    )
    result = chain.generate("Q", [_make_result()], _make_session())
    assert result.confidence == "high"


def test_chain_sources_empty_on_llm_failure():
    llm = MagicMock()
    llm.structured_predict.side_effect = RuntimeError("API timeout")
    chain = GenerationChain(llm)
    result = chain.generate("Q", [_make_result()], _make_session())
    assert result.is_sufficient is False
    assert result.sources == []
