"""Agent definitions and LLM runtime configurations."""

import os
from pathlib import Path
from typing import Any, Dict
import yaml
from crewai import Agent, LLM

from backend.tools.search_tools import free_web_search, scrape_tool


_SHARED_LLM = None

def get_configured_llm() -> LLM:
    """Instantiate the unified LLM wrapper according to active environment settings."""
    global _SHARED_LLM
    if _SHARED_LLM is not None:
        return _SHARED_LLM

    provider = os.getenv("LLM_PROVIDER", "gemini").lower().strip()

    if provider == "gemini":
        model = os.getenv("GEMINI_MODEL", "gemini/gemini-1.5-flash")
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is missing from environment")
        _SHARED_LLM = LLM(model=model, api_key=api_key, temperature=0.3)
    elif provider == "groq":
        model = os.getenv("GROQ_MODEL", "groq/openai/gpt-oss-20b")
        api_key = os.getenv("GROQ_API_KEY")
        _SHARED_LLM = LLM(
            model=model,
            api_key=api_key,
            temperature=0.3,
            max_tokens=4096,
            num_retries=3,
        )
    elif provider == "ollama":
        model = os.getenv("OLLAMA_MODEL", "ollama/llama3.1:8b")
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        _SHARED_LLM = LLM(
            model=model,
            base_url=base_url,
            temperature=0.3,
            frequency_penalty=0.3,
            max_tokens=4096,
        )
    else:
        raise ValueError(f"Unsupported LLM provider '{provider}'.")

    return _SHARED_LLM


def load_yaml_config(file_path: Path) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class ResearchCrewAgents:
    """Factory for initializing specialized agents across the 5 roles."""

    def __init__(self, config_dir: Path) -> None:
        self.config = load_yaml_config(config_dir / "agents.yaml")
        self.llm = get_configured_llm()

    def planner(self) -> Agent:
        return Agent(
            role=self.config["planner"]["role"],
            goal=self.config["planner"]["goal"],
            backstory=self.config["planner"]["backstory"],
            tools=[],
            llm=self.llm,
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
            llm=self.llm,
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
            llm=self.llm,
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
            llm=self.llm,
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
            llm=self.llm,
            allow_delegation=False,
            verbose=True,
            memory=False,
        )
