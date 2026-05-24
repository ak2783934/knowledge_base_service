import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from app.retrieval.models import RetrievalResult

# Maximum turns kept in context per session.
# Older turns are dropped to stay within LLM context limits.
MAX_HISTORY_TURNS = 10


@dataclass
class Turn:
    query: str
    answer: str
    sources: list[RetrievalResult]
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class QuerySession:
    session_id: str
    domain_name: str
    turns: list[Turn] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)

    def add_turn(self, query: str, answer: str, sources: list[RetrievalResult]) -> None:
        self.turns.append(Turn(query=query, answer=answer, sources=sources))
        if len(self.turns) > MAX_HISTORY_TURNS:
            self.turns = self.turns[-MAX_HISTORY_TURNS:]

    def as_message_history(self) -> list[dict]:
        """Returns prior turns formatted for LLM message history."""
        messages = []
        for turn in self.turns:
            messages.append({"role": "user", "content": turn.query})
            messages.append({"role": "assistant", "content": turn.answer})
        return messages


class SessionStore:
    """
    Thread-safe in-memory session store.
    Keyed by session_id (UUID string). Sessions are ephemeral:
    they are lost on process restart, which is acceptable for
    conversational context (not durable state).
    """

    def __init__(self) -> None:
        self._sessions: dict[str, QuerySession] = {}
        self._lock = threading.Lock()

    def create(self, domain_name: str) -> QuerySession:
        session = QuerySession(
            session_id=str(uuid.uuid4()),
            domain_name=domain_name,
        )
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> QuerySession | None:
        with self._lock:
            return self._sessions.get(session_id)

    def get_or_create(self, session_id: str | None, domain_name: str) -> QuerySession:
        if session_id:
            session = self.get(session_id)
            if session:
                return session
        return self.create(domain_name)

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)


# Singleton store — shared across requests in the same process
session_store = SessionStore()
