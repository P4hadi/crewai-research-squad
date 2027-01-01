"""UI-only regressions with mocked session APIs."""
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from frontend.session_ui import record_phase, reset_execution, verification_label

APP = Path(__file__).resolve().parents[1] / "frontend/app.py"


def test_phase_history_resets_and_deduplicates():
    state = {}
    for _ in range(30):
        record_phase(state, 1, "awaiting_approval")
    assert state["execution_events"] == ["Research ready - awaiting source approval"]
    record_phase(state, 1, "writing")
    assert len(state["execution_events"]) == 2
    record_phase(state, 2, "completed")
    assert state["execution_events"] == ["Report completed"]
    reset_execution(state, None)
    assert state["execution_events"] == []
    record_phase(state, 1, "researching")
    assert state["execution_events"] == ["Planning and researching sources"]


@pytest.mark.parametrize("state,score,label", [
    ("needs_review", 9.2, "Needs review (9.2/10)"),
    ("completed", 10, "Review completed (10/10)"),
    ("review_unavailable", None, "Review unavailable"),
])
def test_verification_label(state, score, label):
    assert verification_label({"review_status": state, "score": score}).endswith(label)


@pytest.mark.parametrize("status", ["completed", "awaiting_approval"])
def test_session_workspace(monkeypatch, tmp_path, status):
    monkeypatch.chdir(tmp_path)
    # A shared historical log must never appear in either workspace.
    (tmp_path / "output").mkdir()
    (tmp_path / "output/crew_execution.log").write_text("STALE SESSION DATA", encoding="utf8")
    payload = {"id": 38, "topic": "Current topic", "status": status,
               "created_at": "2026-12-30T06:00:00", "completed_at": "2026-12-30T06:10:00",
               "final_report": "# Current topic\n\nFinished report.",
               "claim_verification": {"review_status": "needs_review", "score": 9.2,
                   "message": "Original draft retained.", "finding_count": 1,
                   "diagnostics": {"stage": "repair"},
                   "flagged_claims": [{"sentence": "A claim.", "issue": "Check scope.",
                                      "evidence_excerpt": "Evidence.", "cited_source": 1}]}}
    def get(url, **kwargs):
        result = Mock(status_code=200)
        if url.endswith("/sources"):
            result.json.return_value = [{"id": 7, "title": "Current source",
                "url": "https://example.edu/study", "authority_tier": "Tier 1: Institutional"}]
        elif url.endswith("/sessions"):
            result.json.return_value = [{"id": 38, "topic": "Current topic", "status": status},
                                        {"id": 39, "topic": "Another topic", "status": status}]
        else:
            result.json.return_value = dict(payload, id=int(url.rsplit("/", 1)[-1]))
        return result
    monkeypatch.setattr("requests.get", get)
    app = AppTest.from_file(str(APP), default_timeout=20)
    app.session_state["session_id"] = 38
    app.run()
    assert not app.exception
    assert "STALE SESSION DATA" not in " ".join(block.value for block in app.code)
    logs = next(item for item in app.expander if item.label == "Execution Logs")
    assert not logs.proto.expanded
    assert not any("Live Execution Logs" in item.label for item in app.expander)
    if status == "completed":
        verification = next(item for item in app.expander if item.label.startswith("Semantic Claim Verification"))
        assert verification.label.endswith("Needs review (9.2/10)") and not verification.proto.expanded
        technical = next(item for item in app.expander if item.label == "Technical Diagnostics JSON")
        assert not technical.proto.expanded
        assert any("Finished report." in block.value for block in app.markdown)
    else:
        assert len(app.checkbox) == 1
        assert not any("Document Stream" in item.label for item in app.expander)
    # Switching sessions resets the event history, even with the same phase.
    app.session_state["execution_events"].append("Old session event")
    next(button for button in app.sidebar.button if button.key == "h_39").click().run()
    assert not app.exception
    assert "Old session event" not in app.session_state["execution_events"]
    app.sidebar.button[0].click().run()
    assert not app.exception
    assert app.session_state["session_id"] is None
    assert app.session_state["execution_events"] == []
