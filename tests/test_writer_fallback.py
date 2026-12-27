"""Provider failover without live requests or project database/output access."""

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend import main
from backend.crew import Crew
from backend.agents import crew_agents as agents
from backend.tasks import claim_verifier as verifier


PRIMARY = "gemini/gemini-3.8-flash"
LITE = "gemini/gemini-3.5-flash-lite"
GROQ = "groq/openai/gpt-oss-20b"


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_MODEL", PRIMARY)
    monkeypatch.delenv("WRITER_FALLBACK_MODELS", raising=False)
    sleep = Mock()
    monkeypatch.setattr(agents, "time", SimpleNamespace(sleep=sleep))
    return sleep


def test_writer_503_completes_report_on_lite(providers, monkeypatch, tmp_path, caplog):
    session = SimpleNamespace(status="writing")
    db = AsyncMock()
    db.get.return_value = session
    db.execute.return_value = Mock()
    db.execute.return_value.scalars.return_value.first.return_value = None
    context = AsyncMock()
    context.__aenter__.return_value = db
    monkeypatch.setattr(main, "AsyncSessionLocal", lambda: context)
    shutil.copytree(Path(main.__file__).parent / "config", tmp_path / "backend/config")
    monkeypatch.setattr(main, "__file__", str(tmp_path / "backend" / "main.py"))
    (tmp_path / "output").mkdir()
    monkeypatch.setattr(main, "verify_and_repair", lambda body, sources: (body, {"score": 9.3}))
    calls = []

    def kickoff(crew, inputs):
        writer = crew.agents[0]
        assert writer.max_retry_limit == 0
        model = writer.llm.model.removeprefix("gemini/")
        calls.append(model)
        if not model.endswith("flash-lite"):
            raise RuntimeError("503 UNAVAILABLE: currently experiencing high demand")
        assert "Approved evidence" in inputs["approved_sources"]
        return "# Study\n\n## Abstract\n\nFindings [1]."

    monkeypatch.setattr(Crew, "kickoff", kickoff)
    source = {"url": "https://example.edu/item", "title": "Evidence for study", "snippet": "Approved evidence"}
    asyncio.run(main.run_writing_phase_task(42, "Study", [source]))
    assert session.status == "completed"
    assert calls == [model.removeprefix("gemini/") for model in (PRIMARY, PRIMARY, LITE)]
    providers.assert_called_once_with(5)
    assert f"falling back to {LITE}" in caplog.text
    assert session.final_report.count("## References") == 1
    assert session.final_report.endswith("(https://example.edu/item)\n")
    assert (tmp_path / "output/session_42.md").read_text(encoding="utf8") == session.final_report


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("429 RESOURCE_EXHAUSTED"),
                                   RuntimeError("UNAVAILABLE"), RuntimeError("timed out")])
@pytest.mark.parametrize("prompt", [verifier.REVIEW_PROMPT, verifier.REPAIR_PROMPT])
def test_verification_calls_switch_immediately(providers, monkeypatch, error, prompt):
    complete = Mock(side_effect=[error, "ok"])
    monkeypatch.setattr(verifier, "_complete", complete)
    primary = GROQ if prompt == verifier.REVIEW_PROMPT else PRIMARY
    assert verifier._ask(primary, prompt, {"fixture": 1}) == "ok"
    assert [call.args[0] for call in complete.call_args_list] == [primary, LITE]
    providers.assert_not_called()


def test_filter_duplicates_missing_keys_and_exhaustion(providers, monkeypatch):
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", f" {PRIMARY}, , {GROQ}, {LITE}, {LITE}")
    monkeypatch.delenv("GROQ_API_KEY")
    fail = Mock(side_effect=TimeoutError())
    with pytest.raises(TimeoutError):
        agents.with_model_fallback("Writer", PRIMARY, fail, retry=True)
    assert [call.args[0] for call in fail.call_args_list] == [PRIMARY, PRIMARY, LITE]
    providers.assert_called_once_with(5)


def test_invalid_credentials_do_not_trigger_fallback(providers):
    fail = Mock(side_effect=RuntimeError("401 unauthorized"))
    with pytest.raises(RuntimeError, match="401"):
        agents.with_model_fallback("Writer", PRIMARY, fail, retry=True)
    fail.assert_called_once_with(PRIMARY)
    providers.assert_not_called()


def test_custom_chain_uses_groq_after_gemini_quota(providers, monkeypatch):
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", f"{GROQ}, {LITE}")
    complete = Mock(side_effect=[RuntimeError("429 RESOURCE_EXHAUSTED"), "done"])
    assert agents.with_model_fallback("Writer", PRIMARY, complete) == "done"
    assert [call.args[0] for call in complete.call_args_list] == [PRIMARY, GROQ]
    providers.assert_not_called()
