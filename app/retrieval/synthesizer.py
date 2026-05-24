"""
Thin compatibility shim. All generation logic now lives in app/generation/chain.py.
Kept so existing call sites don't break during the transition.
"""

from app.generation.chain import GenerationChain
from app.generation.models import GenerationResult
from app.retrieval.models import RetrievalResult
from app.retrieval.session import QuerySession


class AnswerSynthesizer:
    def __init__(self, llm):
        self._chain = GenerationChain(llm)

    def synthesize(
        self,
        query: str,
        results: list[RetrievalResult],
        session: QuerySession,
    ) -> GenerationResult:
        return self._chain.generate(query, results, session)
