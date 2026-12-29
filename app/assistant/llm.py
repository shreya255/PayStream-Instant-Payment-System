"""Language models for the assistant: Ollama (free, local) and, optionally, any server
with an OpenAI-compatible API.

Model ids name their provider: "ollama/qwen2.5:3b", "openai/gpt-4o-mini". The picker
offers what Ollama has pulled plus OPENAI_MODELS; a request may only name one of those.
"""

import logging
import time
from dataclasses import dataclass

import httpx
from fastapi import HTTPException
from langchain_core.language_models.chat_models import BaseChatModel

from app.config import settings

log = logging.getLogger("paystream.assistant")


class ModelUnavailable(Exception):
    """The language model could not be reached or failed to answer."""


@dataclass
class ModelInfo:
    id: str
    provider: str
    name: str


@dataclass
class Catalog:
    provider: str
    default: str | None
    models: list[ModelInfo]
    reachable: bool
    problem: str | None = None


# How long to trust the last look at Ollama. Asking a port nobody listens on can take
# seconds on Windows, and every page load and every question asks.
OLLAMA_CHECK_SECONDS = 20.0
_last_check: dict[str, tuple[float, tuple[list[ModelInfo], str | None]]] = {}


def _ollama_models() -> tuple[list[ModelInfo], str | None]:
    url = settings.ollama_base_url
    seen = _last_check.get(url)
    if seen and time.monotonic() - seen[0] < OLLAMA_CHECK_SECONDS:
        return list(seen[1][0]), seen[1][1]
    found = _ask_ollama()
    _last_check[url] = (time.monotonic(), found)
    return list(found[0]), found[1]


def _ask_ollama() -> tuple[list[ModelInfo], str | None]:
    try:
        reply = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=2.0)
        reply.raise_for_status()
        names = sorted(m["name"] for m in reply.json().get("models", []))
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return [], f"Ollama is not reachable at {settings.ollama_base_url} ({type(exc).__name__})."
    if not names:
        return [], f"Ollama has no models yet. Download one with: ollama pull {settings.llm_model}"
    return [ModelInfo(f"ollama/{n}", "ollama", n) for n in names], None


def _openai_models() -> list[ModelInfo]:
    if not settings.openai_base_url:
        return []
    names = [n.strip() for n in settings.openai_models.split(",") if n.strip()]
    return [ModelInfo(f"openai/{n}", "openai", n) for n in names]


def catalog() -> Catalog:
    provider = settings.llm_provider
    if provider == "none":
        return Catalog("none", None, [], False, "The assistant is set to answer without a model.")
    models, problem = _ollama_models() if provider == "ollama" else ([], None)
    models += _openai_models()
    wanted = f"{provider}/{settings.llm_model}"
    names = [m.id for m in models]
    default = wanted if wanted in names else (names[0] if names else None)
    if provider == "openai" and not models:
        problem = "Set OPENAI_BASE_URL and OPENAI_MODELS to use an OpenAI-compatible server."
    return Catalog(provider, default, models, bool(models), problem)


def resolve(model_id: str | None) -> tuple[str | None, str | None]:
    """The model to use for a request, or (None, why not). Refuses unknown ids."""
    cat = catalog()
    if model_id and model_id not in {m.id for m in cat.models}:
        if cat.reachable:
            raise HTTPException(422, "That model is not available.")
        return None, cat.problem
    return (model_id or cat.default), (None if cat.default or model_id else cat.problem)


def chat_model(model_id: str) -> BaseChatModel:
    provider, _, name = model_id.partition("/")
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=name,
            base_url=settings.ollama_base_url,
            temperature=0,
            num_ctx=4096,
            keep_alive="10m",
            client_kwargs={"timeout": settings.llm_timeout_seconds},
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model_name=name,
            openai_api_base=settings.openai_base_url,
            openai_api_key=settings.openai_api_key or "not-needed",
            temperature=0,
            request_timeout=settings.llm_timeout_seconds,
            max_retries=1,
        )
    raise ModelUnavailable(f"unknown provider {provider}")
