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


def _model_name(provider: str, model: str) -> str:
    name = model.strip().removeprefix(provider + "/")
    if name.startswith(("groq/", "gemini/")):
        raise ValueError(f"Expected a {provider} model")
    return f"{provider}/{name}"


def writer_model() -> str:
    model = os.getenv("WRITER_MODEL") or os.getenv("GROQ_MODEL") or "openai/gpt-oss-20b"
    return _model_name("groq", model)


def research_model() -> str:
    if not os.getenv("GEMINI_API_KEY", "").strip():
        return writer_model()
    return _model_name("gemini", os.getenv("PLANNER_MODEL") or "gemini-3.5-flash-lite")


def log_provider_split() -> None:
    if not os.getenv("GEMINI_API_KEY", "").strip():
        logger.warning("GEMINI_API_KEY missing. Falling back to Groq for Phase 1.")
    logger.info("Phase 1 (Plan/Research): %s | Phase 2 (Write/Cite): %s",
                research_model(), writer_model())


@lru_cache(maxsize=1)
def get_writer_llm() -> LLM:
    return LLM(model=writer_model(), api_key=os.getenv("GROQ_API_KEY"),
               temperature=0.3, max_tokens=4096, num_retries=3)


@lru_cache(maxsize=2)
def get_research_llm(*, planning: bool = False) -> LLM:
    model = research_model()
    if model.startswith("groq/"):
        if not planning:
            return get_writer_llm()
        return LLM(model=model, api_key=os.getenv("GROQ_API_KEY"),
                   temperature=0.3, max_tokens=600)
    # Gemini 3+ uses the provider's reasoning-aware temperature defaults.
    return LLM(model=model, api_key=os.environ["GEMINI_API_KEY"],
               max_tokens=600 if planning else 4096)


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
