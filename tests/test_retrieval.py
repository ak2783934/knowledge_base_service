import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.retrieval.models import RetrievalResult, SearchQuery
from app.retrieval.searcher import (
    HybridSearcher,
    _build_qdrant_filter,
    _confidence,
    _reciprocal_rank_fusion,
)
from app.retrieval.session import QuerySession, SessionStore
from app.retrieval.synthesizer import AnswerSynthesizer, _aggregate_confidence


# ── RRF unit tests (pure, no IO) ──────────────────────────────────────────────

def test_rrf_document_in_both_lists_scores_higher():
    semantic = ["a", "b", "c"]
    lexical  = ["b", "a", "d"]
    scores = _reciprocal_rank_fusion(semantic, lexical)

    # "a" is rank-1 semantic, rank-2 lexical → should outscore "d" (lexical only)
    assert scores["a"] > scores["d"]
    # "b" is in both lists → should outscore "c" (semantic only, same rank as "b")
    assert scores["b"] > scores["c"]


def test_rrf_document_only_in_one_list_still_scores():
    scores = _reciprocal_rank_fusion(["x"], ["y"])
    assert scores["x"] > 0
    assert scores["y"] > 0


def test_rrf_empty_lists_return_empty():
    assert _reciprocal_rank_fusion([], []) == {}


def test_rrf_same_document_top_of_both_gets_maximum_score():
    scores = _reciprocal_rank_fusion(["doc1", "doc2"], ["doc1", "doc3"])
    # doc1 is rank-1 in both lists
    assert scores["doc1"] == pytest.approx(1 / 61 + 1 / 61)


def test_rrf_rank_order_preserved_in_combined_score():
    # doc_a rank 1 semantic, doc_b rank 2 semantic, neither in lexical
    scores = _reciprocal_rank_fusion(["doc_a", "doc_b"], [])
    assert scores["doc_a"] > scores["doc_b"]


# ── Confidence labelling ───────────────────────────────────────────────────────

def test_confidence_high_when_in_both_and_score_above_threshold():
    level, reason = _confidence(0.030, in_semantic=True, in_lexical=True)
    assert level == "high"
    assert "semantic + keyword" in reason


def test_confidence_medium_when_semantic_only_reasonable_score():
    level, reason = _confidence(0.016, in_semantic=True, in_lexical=False)
    assert level == "medium"
    assert reason == "semantic only"


def test_confidence_low_when_single_list_and_low_score():
    level, reason = _confidence(0.005, in_semantic=False, in_lexical=True)
    assert level == "low"
    assert reason == "keyword only"


# ── Qdrant filter builder ──────────────────────────────────────────────────────

def test_qdrant_filter_none_when_no_constraints():
    assert _build_qdrant_filter(None, None) is None


def test_qdrant_filter_includes_entity_type():
    f = _build_qdrant_filter("Note", None)
    assert f is not None
    keys = [c.key for c in f.must]
    assert "entity_type_name" in keys


def test_qdrant_filter_includes_parent_id():
    parent_id = uuid.uuid4()
    f = _build_qdrant_filter(None, parent_id)
    assert f is not None
    keys = [c.key for c in f.must]
    assert "parent_entity_id" in keys


def test_qdrant_filter_includes_both_constraints():
    f = _build_qdrant_filter("Note", uuid.uuid4())
    assert len(f.must) == 2


# ── Session store ──────────────────────────────────────────────────────────────

def test_session_create_and_retrieve():
    store = SessionStore()
    session = store.create("legal")
    assert store.get(session.session_id) is session


def test_session_get_nonexistent_returns_none():
    store = SessionStore()
    assert store.get("nonexistent-id") is None


def test_session_get_or_create_returns_existing():
    store = SessionStore()
    s1 = store.create("legal")
    s2 = store.get_or_create(s1.session_id, "legal")
    assert s1.session_id == s2.session_id


def test_session_history_truncated_at_max_turns():
    from app.retrieval.session import MAX_HISTORY_TURNS
    session = QuerySession(session_id="test", domain_name="legal")
    for i in range(MAX_HISTORY_TURNS + 5):
        session.add_turn(query=f"q{i}", answer=f"a{i}", sources=[])
    assert len(session.turns) == MAX_HISTORY_TURNS


def test_session_as_message_history_format():
    session = QuerySession(session_id="test", domain_name="legal")
    session.add_turn("What is case C-001?", "It is a civil case.", [])
    history = session.as_message_history()
    assert history[0]["role"] == "user"
    assert history[1]["role"] == "assistant"


# ── Synthesizer ────────────────────────────────────────────────────────────────

def _make_result(confidence="high", reason="semantic + keyword") -> RetrievalResult:
    return RetrievalResult(
        entity_id=uuid.uuid4(),
        entity_type="Case",
        text="Case Number: C-001\nOutcome: dismissed",
        source_file_id=uuid.uuid4(),
        source_filename="case_file.pdf",
        page_start=3,
        page_end=5,
        rrf_score=0.030,
        confidence=confidence,
        confidence_reason=reason,
        in_semantic=True,
        in_lexical=True,
    )


def test_synthesizer_no_results_returns_canned_response():
    llm = MagicMock()
    synth = AnswerSynthesizer(llm)
    session = QuerySession(session_id="s1", domain_name="legal")
    result = synth.synthesize("What cases exist?", [], session)
    assert "do not contain enough information" in result.answer
    llm.chat.assert_not_called()


def test_synthesizer_calls_llm_with_context():
    llm = MagicMock()
    llm.chat.return_value = MagicMock(message=MagicMock(content="The case was dismissed. [Source: case_file.pdf, pp.3–5]"))

    synth = AnswerSynthesizer(llm)
    session = QuerySession(session_id="s1", domain_name="legal")
    result = synth.synthesize("What happened in case C-001?", [_make_result()], session)

    assert llm.chat.called
    assert "dismissed" in result.answer


def test_synthesizer_adds_turn_to_session():
    llm = MagicMock()
    llm.chat.return_value = MagicMock(message=MagicMock(content="Answer."))

    synth = AnswerSynthesizer(llm)
    session = QuerySession(session_id="s1", domain_name="legal")
    synth.synthesize("Query 1", [_make_result()], session)

    assert len(session.turns) == 1
    assert session.turns[0].query == "Query 1"


def test_synthesizer_includes_prior_turns_in_messages():
    llm = MagicMock()
    llm.chat.return_value = MagicMock(message=MagicMock(content="Follow-up answer."))

    synth = AnswerSynthesizer(llm)
    session = QuerySession(session_id="s1", domain_name="legal")
    session.add_turn("Prior question?", "Prior answer.", [])  # pre-existing turn

    synth.synthesize("Follow-up question?", [_make_result()], session)

    call_messages = llm.chat.call_args[0][0]
    contents = [m.content for m in call_messages]
    assert any("Prior question?" in c for c in contents)


def test_aggregate_confidence_takes_highest():
    results = [
        _make_result("low"),
        _make_result("high"),
        _make_result("medium"),
    ]
    assert _aggregate_confidence(results) == "high"


def test_retrieval_result_citation_format():
    r = _make_result()
    r.source_filename = "report.pdf"
    r.page_start = 4
    r.page_end = 6
    assert r.citation == "report.pdf, pp.4–6"


def test_retrieval_result_citation_single_page():
    r = _make_result()
    r.source_filename = "doc.pdf"
    r.page_start = 7
    r.page_end = 7
    assert r.citation == "doc.pdf, p.7"


# ── Integration test (requires live stack) ─────────────────────────────────────

@pytest.mark.integration
def test_hybrid_search_returns_results_for_known_domain(pg_session, qdrant_client, embed_model):
    query = SearchQuery(text="civil case dismissed", domain_name="legal", top_k=5)
    searcher = HybridSearcher(db=pg_session, qdrant=qdrant_client, embed_model=embed_model)
    results = searcher.search(query)
    # Results may be empty if no data is seeded, but must not raise
    assert isinstance(results, list)
    for r in results:
        assert r.rrf_score > 0
        assert r.confidence in ("high", "medium", "low")
