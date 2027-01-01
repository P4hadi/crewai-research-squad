"""Agent definitions and LLM runtime configurations."""

import json
import logging
import os
import re
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, TypeVar
import yaml
from crewai import Agent, LLM

from backend.tools.search_tools import free_web_search, scrape_tool


logger = logging.getLogger(__name__)


DEFAULT_PLANNER = "groq/openai/gpt-oss-20b"
DEFAULT_WRITER = "gemini/gemini-3.8-flash"


DEFAULT_WRITER_FALLBACKS = "gemini/gemini-3.5-flash-lite,groq/openai/gpt-oss-120b,groq/openai/gpt-oss-20b"

# Input migration only: these aliases must never become configured LLM calls.
LEGACY_GROQ_ALIASES = {"groq/llama-3.3-70b-versatile": "groq/openai/gpt-oss-120b"}


def configured_model(model: str) -> str:
    model = model.strip()
    return LEGACY_GROQ_ALIASES.get(model, LEGACY_GROQ_ALIASES.get("groq/" + model, model))
T = TypeVar("T")


def _fallback_chain(primary: str) -> list[str]:
    models = []
    fallbacks = os.getenv("WRITER_FALLBACK_MODELS", DEFAULT_WRITER_FALLBACKS)
    for entry in [primary, *fallbacks.split(",")]:
        model = configured_model(entry)
        provider, _, name = model.partition("/")
        if provider not in {"gemini", "groq"} or not name or model in models:
            continue
        if os.getenv(provider.upper() + "_API_KEY", "").strip():
            models.append(model)
    return models


_TERMINAL_CODES = {"invalid_api_key", "authentication_error", "unsupported_parameter",
                   "model_not_found", "model_decommissioned"}
_SAFE_CODES = _TERMINAL_CODES | {
    "json_validate_failed", "json_generation_failed", "context_length_exceeded",
    "rate_limit_exceeded", "invalid_request_error", "server_error",
    "invalid_json", "request_too_large", "tool_use_failed", "token_limit_exceeded",
}
INPUT_SIZE_ERRORS = {"context_length_exceeded", "request_too_large", "token_limit_exceeded"}
_VERIFIER_REJECTIONS = INPUT_SIZE_ERRORS | {"json_validate_failed", "json_generation_failed"}


def provider_error(exc: BaseException) -> tuple[int | None, str | None]:
    """Read SDK metadata only. Never copy messages or rejected generations."""
    status = subtype = None
    bad_request = False
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        response = getattr(exc, "response", None)
        for value in (getattr(exc, "status_code", None), getattr(response, "status_code", None),
                      getattr(exc, "code", None)):
            if isinstance(value, (int, str)) and re.fullmatch(r"[45]\d\d", str(value)):
                status = status or int(value)
        status = status or {"InternalServerError": 500, "BadGateway": 502, "BadGatewayError": 502,
                            "ServiceUnavailable": 503, "ServiceUnavailableError": 503,
                            "GatewayTimeout": 504, "GatewayTimeoutError": 504, "NotFoundError": 404}.get(type(exc).__name__)
        bad_request |= type(exc).__name__ == "BadRequestError"
        body = getattr(exc, "body", None)
        if isinstance(body, (str, bytes)):
            try:
                body = json.loads(body)
            except ValueError:
                body = None
        if response is not None and callable(getattr(response, "json", None)):
            try:
                data = response.json()
            except Exception:
                # An unreadable SDK response must not replace the original error.
                data = None
        else:
            data = None
        attributes = {"code": getattr(exc, "code", None), "type": getattr(exc, "type", None)}
        for item in (body, data, attributes):
            if not isinstance(item, dict):
                continue
            for fields in (item.get("error"), item):
                if not isinstance(fields, dict):
                    continue
                for field in ("code", "type", "reason"):
                    code = fields.get(field)
                    if isinstance(code, str) and code.lower() in _SAFE_CODES:
                        if subtype in (None, "invalid_request_error") or code.lower() in _TERMINAL_CODES:
                            subtype = code.lower()
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    if status is not None and 500 <= status <= 599 and subtype not in _TERMINAL_CODES:
        subtype = "server_error"
    return status or (400 if bad_request else None), subtype


def _transient_reason(error: BaseException) -> str | None:
    """Handle SDK status codes as well as exceptions wrapped by CrewAI."""
    status, subtype = provider_error(error)
    if status is not None and 500 <= status <= 599 and subtype not in _TERMINAL_CODES:
        return "server_error"
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        response = getattr(error, "response", None)
        status = (getattr(error, "status_code", None) or getattr(error, "code", None)
                  or getattr(response, "status_code", None))
        if str(status) in {"401", "403"}:
            return None
        if str(status) in {"429", "503"}:
            return str(status)
        message = f"{type(error).__name__} {error}"
        if re.search(r"returned no content|none or empty response|empty (?:writer )?response|"
                     r"writer returned no report", message, re.I):
            return "empty response"
        if re.search(r"\b(?:RateLimitError|rate limit exceeded|tokens per minute|TPM limit)\b", message, re.I):
            return "rate limit"
        if str(status).isdigit() and 400 <= int(status) < 500 and int(status) != 408:
            return None
        if (isinstance(error, TimeoutError) or str(status) == "408"
                or "timeout" in type(error).__name__.lower()):
            return "timeout"
        match = re.search(r"\b(?:503|429|UNAVAILABLE|RESOURCE_EXHAUSTED|TIMEOUT|TIMED OUT)\b",
                          message, re.I)
        if match:
            return match.group().upper()
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return None


class VerifierResponseError(ValueError):
    """Rejected review output. Never retain the rejected text in the error."""

    def __init__(self, category: str, field: str | None = None):
        self.field = field if field in {"score", "material_errors", "sentence", "cited_source",
                                       "evidence_excerpt", "issue"} else None
        self.category = category if category in {
            "malformed_json", "missing_field", "unexpected_field", "invalid_value"
        } else "invalid_value"
        super().__init__(self.category)


def with_model_fallback(role: str, primary: str, call: Callable[[str], T], *, retry: bool = False) -> T:
    """Allow one optional retry on the primary, then one attempt per remaining model."""
    chain = _fallback_chain(primary)
    if not chain:
        raise ValueError(f"No configured provider key for {role}")
    # At most two switches, even when a typed HTTP 400 precedes bad output.
    bounded = role in {"Claim Verifier", "Claim repair"}
    if bounded:
        chain = chain[:3]
    for index, model in enumerate(chain):
        attempts = 2 if retry and not bounded and index == 0 else 1
        for attempt in range(attempts):
            try:
                return call(model)
            except Exception as exc:
                status, subtype = provider_error(exc)
                # Missing Writer models are configuration-specific; try the next
                # configured model once. Keep authentication and verifier client bugs terminal.
                missing_writer = role == "Writer" and (
                    status == 404 or subtype in {"model_not_found", "model_decommissioned"}
                    or (status is None and re.search(
                        r"\b(?:NotFoundError|model_not_found|model_decommissioned)\b",
                        f"{type(exc).__name__} {exc}", re.I)))
                if status in (401, 403) or (subtype in _TERMINAL_CODES and not missing_writer):
                    raise
                if missing_writer:
                    reason = "model_not_found"
                elif bounded and isinstance(exc, VerifierResponseError):
                    reason = exc.category
                elif status == 400:
                    if not bounded or subtype not in _VERIFIER_REJECTIONS:
                        raise
                    reason = subtype
                else:
                    reason = _transient_reason(exc)
                if not reason:
                    raise
                if attempt + 1 < attempts and reason not in {"empty response", "model_not_found"}:
                    logger.warning("%s model %s unavailable (%s); retrying once in 5s", role, model, reason)
                    time.sleep(5)
                    continue
                if index + 1 == len(chain):
                    logger.warning("%s model %s unavailable (%s); fallback chain exhausted", role, model, reason)
                    raise
                logger.warning("%s model %s unavailable (%s); falling back to %s",
                               role, model, reason, chain[index + 1])
                break


def _model_name(provider: str, model: str) -> str:
    name = model.strip().removeprefix(provider + "/")
    if name.startswith(("groq/", "gemini/")):
        raise ValueError(f"Expected a {provider} model")
    return configured_model(f"{provider}/{name}")


def _planner_model() -> str:
    return _model_name("groq", os.getenv("PLANNER_MODEL") or DEFAULT_PLANNER)


def _writer_model() -> str:
    model = configured_model(os.getenv("WRITER_MODEL") or DEFAULT_WRITER)
    return _model_name("groq" if model.startswith("groq/") else "gemini", model)


def research_model() -> str:
    return _planner_model() if os.getenv("GROQ_API_KEY", "").strip() else _writer_model()


def writer_model() -> str:
    primary = _writer_model()
    if primary.startswith("groq/"):
        return primary if os.getenv("GROQ_API_KEY", "").strip() else DEFAULT_WRITER
    if os.getenv("GEMINI_API_KEY", "").strip():
        return primary
    available = _fallback_chain(primary)
    return available[0] if available else _planner_model()


def log_provider_split() -> None:
    if not os.getenv("GROQ_API_KEY", "").strip():
        logger.warning("GROQ_API_KEY missing. Phase 1 will use Gemini.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        logger.warning("GEMINI_API_KEY missing. Phase 2 will use Groq.")
    logger.info(
        "Phase 1 (Plan/Research): %s | Phase 2 (Write/Cite): %s",
        research_model(), writer_model(),
    )


def _phase_llm(model: str, max_tokens: int) -> LLM:
    model = configured_model(model)
    provider = model.split("/", 1)[0]
    key = os.getenv(f"{provider.upper()}_API_KEY", "").strip()
    if not key:
        raise ValueError(f"Missing API key for {provider}")
    if provider == "groq":
        return LLM(model=model, api_key=key, max_tokens=max_tokens, temperature=0.3)
    # Gemini 3+ chooses its own reasoning-aware temperature.
    return LLM(model=model, api_key=key, max_tokens=max_tokens)


def get_writer_llm(model: str | None = None) -> LLM:
    """Own retry timing here instead of stacking SDK and agent retry loops."""
    model = configured_model(model or writer_model())
    if model.startswith("gemini/"):
        return LLM(model=model, api_key=os.environ["GEMINI_API_KEY"].strip(), max_tokens=4096,
                   client_params={"http_options": {"retry_options": {"attempts": 1}}})
    options = {"reasoning_effort": "low"} if model in {"groq/openai/gpt-oss-20b", "groq/openai/gpt-oss-120b"} else {}
    return LLM(model=model, api_key=os.environ["GROQ_API_KEY"].strip(), max_tokens=4096, **options,
               temperature=0.3, num_retries=0)


@lru_cache(maxsize=2)
def get_research_llm(*, planning: bool = False) -> LLM:
    return _phase_llm(research_model(), max_tokens=600 if planning else 4096)


def load_yaml_config(file_path: Path) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class ResearchCrewAgents:
    """Factory for initializing specialized agents across the 5 roles."""

    def __init__(self, config_dir: Path) -> None:
        self.config = load_yaml_config(config_dir / "agents.yaml")

    def planner(self) -> Agent:
        return Agent(
            role=self.config["planner"]["role"],
            goal=self.config["planner"]["goal"],
            backstory=self.config["planner"]["backstory"],
            tools=[],
            llm=get_research_llm(),
            allow_delegation=False,
            verbose=False,
            memory=False,
        )

    def searcher(self) -> Agent:
        return Agent(
            role=self.config["searcher"]["role"],
            goal=self.config["searcher"]["goal"],
            backstory=self.config["searcher"]["backstory"],
            tools=[free_web_search],
            llm=get_research_llm(),
            allow_delegation=False,
            verbose=False,
            memory=False,
            max_iter=3,
        )

    def reader(self) -> Agent:
        return Agent(
            role=self.config["reader"]["role"],
            goal=self.config["reader"]["goal"],
            backstory=self.config["reader"]["backstory"],
            tools=[scrape_tool],
            llm=get_research_llm(),
            allow_delegation=False,
            verbose=False,
            memory=False,
            max_iter=3,
        )

    def critic(self) -> Agent:
        return Agent(
            role=self.config["critic"]["role"],
            goal=self.config["critic"]["goal"],
            backstory=self.config["critic"]["backstory"],
            tools=[],
            llm=get_research_llm(),
            allow_delegation=False,
            verbose=False,
            memory=False,
        )

    def writer(self, model: str | None = None) -> Agent:
        return Agent(
            role=self.config["writer"]["role"],
            goal=self.config["writer"]["goal"],
            backstory=self.config["writer"]["backstory"],
            tools=[],
            llm=get_writer_llm(model),
            max_retry_limit=0,
            allow_delegation=False,
            verbose=True,
            memory=False,
        )
