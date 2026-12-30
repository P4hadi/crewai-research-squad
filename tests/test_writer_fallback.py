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
GROQ_LARGE = "groq/openai/gpt-oss-120b"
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


@pytest.mark.parametrize("winner,blank,missing", [
    (LITE, False, False), (GROQ_LARGE, False, False), (GROQ_LARGE, True, False),
    (GROQ_LARGE, False, True),
])
def test_writer_503_completes_report_on_fallback(providers, monkeypatch, tmp_path, caplog, winner, blank, missing):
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
        if model.startswith("openai/"):
            model = "groq/" + model
        calls.append(model)
        if blank and model == LITE.removeprefix("gemini/"):
            return SimpleNamespace(raw="  ", raw_output=None)
        if missing and model == LITE.removeprefix("gemini/"):
            error = RuntimeError("Configured model missing")
            error.status_code = 404
            error.body = {"error": {"code": "model_not_found"}}
            raise error
        if model != winner.removeprefix("gemini/"):
            raise RuntimeError("503 UNAVAILABLE: currently experiencing high demand")
        assert "Approved evidence" in inputs["approved_sources"]
        return "# Study\n\n## Abstract\n\nFindings [1]."

    monkeypatch.setattr(Crew, "kickoff", kickoff)
    source = {"url": "https://example.edu/item", "title": "Evidence for study", "snippet": "Approved evidence"}
    asyncio.run(main.run_writing_phase_task(42, "Study", [source]))
    assert session.status == "completed"
    expected = [PRIMARY, PRIMARY, LITE]
    if winner == GROQ_LARGE:
        expected.append(GROQ_LARGE)
    assert calls == [model.removeprefix("gemini/") for model in expected]
    providers.assert_called_once_with(5)
    assert f"falling back to {LITE}" in caplog.text
    assert session.final_report.count("## References") == 1
    assert session.final_report.endswith("(https://example.edu/item)\n")
    assert (tmp_path / "output/session_42.md").read_text(encoding="utf8") == session.final_report


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("429 RESOURCE_EXHAUSTED"),
                                   RuntimeError("UNAVAILABLE"), RuntimeError("timed out")])
@pytest.mark.parametrize("prompt", [verifier.REVIEW_PROMPT, verifier.REPAIR_PROMPT])
def test_verification_calls_switch_immediately(providers, monkeypatch, error, prompt):
    reply = '{"score":9,"material_errors":[]}' if prompt == verifier.REVIEW_PROMPT else "ok"
    complete = Mock(side_effect=[error, reply])
    monkeypatch.setattr(verifier, "_complete", complete)
    primary = GROQ if prompt == verifier.REVIEW_PROMPT else PRIMARY
    result = verifier._ask(primary, prompt, {"report": "Draft", "sources": {}})
    assert result == (verifier.Review(score=9, material_errors=[]) if prompt == verifier.REVIEW_PROMPT else "ok")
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


@pytest.mark.parametrize("message", ["returned no content", "None or empty response", "RateLimitError"])
def test_empty_or_rate_limited_writer_advances(providers, message):
    call = Mock(side_effect=[RuntimeError(message), "report"])
    assert agents.with_model_fallback("Writer", PRIMARY, call) == "report"
    assert [args.args[0] for args in call.call_args_list] == [PRIMARY, LITE]


def test_groq_writer_options(providers, monkeypatch):
    llm = Mock()
    monkeypatch.setattr(agents, "LLM", llm)
    agents.get_writer_llm(GROQ)
    assert llm.call_args.kwargs["reasoning_effort"] == "low"
    assert llm.call_args.kwargs["max_tokens"] == 4096
    agents.get_writer_llm(GROQ_LARGE)
    assert llm.call_args.kwargs["reasoning_effort"] == "low"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert agents.writer_model() == GROQ_LARGE


def test_groq_evidence_budget_preserves_each_id_and_original(providers):
    snippet = " ".join(f"{i}.12%" for i in range(160))
    rows = [dict(citation_num=i, title=f"Study {i}", url=f"https://{i}.edu/abc", snippet=snippet)
            for i in range(1, 11)]
    for model in (GROQ_LARGE, GROQ):
        evidence = main.writer_evidence(rows, model)
        assert main.litellm.token_counter(model="gpt-4", text=evidence) <= 2500
        assert all(f"[{i}] **Study {i}**" in evidence for i in range(1, 11))
        assert evidence.count("Snippet: 0.12%") == 10
        assert rows[-1]["snippet"] == snippet
    assert rows[-1]["url"] in main.writer_evidence(rows, PRIMARY)
