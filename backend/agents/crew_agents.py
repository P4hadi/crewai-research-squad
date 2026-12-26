"""Agent definitions and LLM runtime configurations."""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict
import yaml
from crewai import Agent, LLM

from backend.tools.search_tools import free_web_search, scrape_tool


logger = logging.getLogger(__name__)


DEFAULT_PLANNER = "groq/openai/gpt-oss-20b"
DEFAULT_WRITER = "gemini/gemini-3.8-flash"


def _model_name(provider: str, model: str) -> str:
    name = model.strip().removeprefix(provider + "/")
    if name.startswith(("groq/", "gemini/")):
        raise ValueError(f"Expected a {provider} model")
    return f"{provider}/{name}"


def _planner_model() -> str:
    return _model_name("groq", os.getenv("PLANNER_MODEL") or DEFAULT_PLANNER)


def _writer_model() -> str:
    return _model_name("gemini", os.getenv("WRITER_MODEL") or DEFAULT_WRITER)


def research_model() -> str:
    return _planner_model() if os.getenv("GROQ_API_KEY", "").strip() else _writer_model()


def writer_model() -> str:
    return _writer_model() if os.getenv("GEMINI_API_KEY", "").strip() else _planner_model()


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
    provider = model.split("/", 1)[0]
    key = os.getenv(f"{provider.upper()}_API_KEY", "").strip()
    if not key:
        raise ValueError(f"Missing API key for {provider}")
    if provider == "groq":
        return LLM(model=model, api_key=key, max_tokens=max_tokens, temperature=0.3)
    # Gemini 3+ chooses its own reasoning-aware temperature.
    return LLM(model=model, api_key=key, max_tokens=max_tokens)


@lru_cache(maxsize=1)
def get_writer_llm() -> LLM:
    return _phase_llm(writer_model(), max_tokens=4096)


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

    def writer(self) -> Agent:
        return Agent(
            role=self.config["writer"]["role"],
            goal=self.config["writer"]["goal"],
            backstory=self.config["writer"]["backstory"],
            tools=[],
            llm=get_writer_llm(),
            allow_delegation=False,
            verbose=True,
            memory=False,
        )
