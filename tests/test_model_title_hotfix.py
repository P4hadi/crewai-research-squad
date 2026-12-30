"""No live provider requests: model migration, Writer 404 failover and PDF banners."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.agents import crew_agents as agents
from backend.tools import search_tools as search

OLD = "groq/llama-3.3-70b-versatile"  # Historical input fixture, never an active model.
REPLACEMENT = "groq/openai/gpt-oss-120b"
PRIMARY = "gemini/gemini-3.8-flash"


def test_no_unavailable_model_in_active_defaults_or_configs(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.delenv("WRITER_FALLBACK_MODELS", raising=False)
    root = Path(agents.__file__).resolve().parents[2]
    assert OLD not in agents.DEFAULT_WRITER_FALLBACKS
    assert agents._fallback_chain(PRIMARY) == [
        PRIMARY, "gemini/gemini-3.5-flash-lite", REPLACEMENT, "groq/openai/gpt-oss-20b"]
    for path in [root / ".env.example", *sorted((root / "backend/config").glob("*.yaml"))]:
        assert OLD.removeprefix("groq/") not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("legacy", [OLD, OLD.removeprefix("groq/")])
def test_legacy_settings_migrate_for_all_agent_paths(monkeypatch, legacy):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("PLANNER_MODEL", legacy)
    monkeypatch.setenv("WRITER_MODEL", legacy)
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", OLD + "," + REPLACEMENT)
    assert agents.research_model() == agents.writer_model() == REPLACEMENT
    assert agents._fallback_chain(PRIMARY) == [PRIMARY, REPLACEMENT]
    llm = Mock(side_effect=lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(agents, "LLM", llm)
    assert agents._phase_llm(legacy, 600).model == REPLACEMENT
    writer = agents.get_writer_llm(legacy)
    assert writer.model == REPLACEMENT and writer.max_tokens == 4096
    assert writer.reasoning_effort == "low"
    monkeypatch.setenv("WRITER_MODEL", PRIMARY)
    assert agents.writer_model() == PRIMARY


class ModelNotFoundError(Exception):
    def __init__(self, status=404):
        self.status_code = status
        self.body = {"error": {"code": "model_not_found"}}
        super().__init__("Model unavailable")


@pytest.mark.parametrize("failure", [
    ModelNotFoundError(),
    RuntimeError("litellm.NotFoundError: code model_not_found"),
    type("NotFoundError", (Exception,), {})("unavailable"),
])
def test_writer_model_not_found_skips_to_next_without_backoff(monkeypatch, failure):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", REPLACEMENT)
    call = Mock(side_effect=[failure, "# Completed report"])
    sleep = Mock()
    monkeypatch.setattr(agents.time, "sleep", sleep)
    assert agents.with_model_fallback("Writer", PRIMARY, call, retry=True) == "# Completed report"
    assert [args.args[0] for args in call.call_args_list] == [PRIMARY, REPLACEMENT]
    sleep.assert_not_called()


def test_auth_errors_still_stop_cleanly(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", REPLACEMENT)
    call = Mock(side_effect=ModelNotFoundError(status=401))
    with pytest.raises(ModelNotFoundError):
        agents.with_model_fallback("Writer", PRIMARY, call)
    assert call.call_count == 1


def test_spaced_pdf_banner_prefers_heading_or_filename():
    banner = "A R T I F I C I A L I N T E L L I G E N C E I N H E A L T H C A R E"
    assert search.clean_title(banner, "") == ""
    title = "Artificial Intelligence in Healthcare"
    assert search.clean_title(banner, "", "# " + title) == title
    assert search.clean_title(banner, "https://agency.gov/artificial-intelligence-in-healthcare.pdf") == \
        "Artificial Intelligence In Healthcare"
    assert search.clean_title(title, "") == title
