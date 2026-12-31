"""The agent with the local models of the settings: the application and the evaluation build
it here, so that what is measured is what the analyst uses."""

from functools import cache

import ollama
from langchain_ollama import ChatOllama
from sqlalchemy.orm import Session

from credit_risk.agent.graph import DocumentAgent
from credit_risk.config import settings
from credit_risk.pipeline import notes

CONTEXT = 12288  # tokens: instructions, tools, whole notes and answer (Ollama default 4096)
MAX_TOKENS = 1024  # of one LLM reply: without it, a model that repeats itself never stops
TIMEOUT = 300  # seconds for one LLM reply


def local_llm(model: str) -> ChatOllama:
    return ChatOllama(
        model=model,
        base_url=settings.ollama_url,
        temperature=0,
        num_ctx=CONTEXT,
        num_predict=MAX_TOKENS,
        reasoning=False,  # no thinking text: slow, and it would use up MAX_TOKENS
        client_kwargs={"timeout": TIMEOUT},
    )


@cache
def ollama_client(url: str) -> ollama.Client:
    """One client for all the questions: making one takes seconds on Windows."""
    return ollama.Client(url)


def embed_question(question: str) -> list[float] | None:
    """The question's embedding, or None without the model: the notes are then searched by
    their words."""
    vectors = notes.embed([question], ollama_client(settings.ollama_url), settings.embedding_model)
    return vectors[0] if vectors else None


def local_agent(session: Session, document_id: int, model: str | None = None) -> DocumentAgent:
    return DocumentAgent(
        session, document_id, local_llm(model or settings.agent_model), embed_question
    )
