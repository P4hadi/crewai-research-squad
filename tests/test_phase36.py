"""Mock-only regressions for bounded review and topic-relevant curation."""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import publication_year, bibtex_entry
from backend.tools.publications import curate
from test_audit_regressions import Page, mock_pages


class JsonRejection(RuntimeError):
    status_code = 400
    body = {"error": {"code": "json_validate_failed", "failed_generation": "PRIVATE REPORT"}}


def reply(content):
    return Mock(choices=[Mock(message=Mock(content=content))])


@pytest.mark.parametrize("stage", ["review", "repair", "recheck"])
def test_same_groq_plain_json_retry_is_locally_validated(monkeypatch, stage):
    monkeypatch.setenv("GROQ_API_KEY", "fixture-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-secret")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "gemini/backup")
    repair = stage == "repair"
    raw = '{"replacements":["Revised [1]."]}' if repair else '{"score":9.4,"material_errors":[]}'
    complete = Mock(side_effect=[JsonRejection("PRIVATE REPORT fixture-secret"), reply(raw)])
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    metadata = {"stage": stage, "failed_attempts": []}
    token = verifier._request.set(metadata)
    try:
        result = verifier._ask("groq/openai/gpt-oss-20b", verifier.REPAIR_PROMPT if repair else verifier.REVIEW_PROMPT,
                               {"report": "Original [1].", "sources": {1: {"excerpt": "Approved evidence"}}},
                               validate_repair=verifier._response_object if repair else None)
    finally:
        verifier._request.reset(token)
    assert result["replacements"] == ["Revised [1]."] if repair else result.score == 9.4
    first, second = [call.kwargs for call in complete.call_args_list]
    assert first["model"] == second["model"] == "groq/openai/gpt-oss-20b"
    assert "response_format" in first and "response_format" not in second
    assert metadata["failed_attempts"][0]["stage"] == stage
    assert metadata["failed_attempts"][0]["error_subtype"] == "json_validate_failed"
    assert "PRIVATE REPORT" not in json.dumps(metadata) and "fixture-secret" not in json.dumps(metadata)
    assert verifier._plain_json.get() is False


def test_invalid_plain_json_advances_to_next_model_and_keeps_bounded_history(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "gemini/backup")
    complete = Mock(side_effect=[JsonRejection(), reply('{"score":100,"material_errors":[]}'),
                                reply('{"score":9.1,"material_errors":[]}')])
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    metadata = {"stage": "recheck", "failed_attempts": []}
    token = verifier._request.set(metadata)
    try:
        result = verifier._ask("groq/openai/gpt-oss-20b", verifier.REVIEW_PROMPT,
                               {"report": "Draft", "sources": {}})
    finally:
        verifier._request.reset(token)
    assert result.score == 9.1 and complete.call_count == 3
    assert [x["response_mode"] for x in metadata["failed_attempts"]] == ["json_object", "plain_json"]
    assert complete.call_args.kwargs["model"] == "gemini/backup"
    assert "response_format" in complete.call_args.kwargs


@pytest.mark.parametrize("stage", ["review", "recheck"])
def test_request_budget_preserves_entire_report_and_shared_evidence(monkeypatch, stage):
    body = "Exact cited comparison [1]. " * 450
    evidence = {i: {"excerpt": "Background context. " * 50 + f"Results: Capture rate was {80+i}%. " * 25,
                    "year": "2025"} for i in range(1, 11)}
    warnings = [{"sentence": "Exact cited comparison [1].", "cited_source": 1,
                 "issue": "Repeated reminder", "check_type": "missing_publication_year"}] * 50
    payload = verifier._review_payload(body, evidence, warnings)
    assert payload["report"] == body and set(payload["sources"]) == set(evidence)
    assert len(payload.get("checks", [])) <= 1
    assert len(verifier.REVIEW_PROMPT) + len(json.dumps(payload, ensure_ascii=False)) <= 18000
    assert all(len(s["excerpt"]) <= 1000 for s in payload["sources"].values())
    assert evidence[1]["excerpt"].startswith("Background")  # Original evidence not mutated.


def test_oversized_report_does_not_silently_review_only_a_subset():
    with pytest.raises(verifier.VerifierResponseError):
        verifier._review_payload("Long draft " * 3000, {1: {"excerpt": "Evidence."}}, [])


def test_condensed_evidence_keeps_results_over_year_label_and_repetition():
    introduction = "[Primary Abstract | Year: 2025] " + "Background context " * 5 + ". "
    result = "Results: Capture rate was 90%, at $80 per tonne CO2 captured."
    evidence = {i: {"year": "2025", "excerpt": introduction * 12 + result} for i in range(1, 11)}
    payload = verifier._review_payload("Exact cited comparison [1]. " * 450, evidence, [])
    assert all(result in row["excerpt"] for row in payload["sources"].values())
    assert len(verifier.REVIEW_PROMPT) + len(json.dumps(payload, ensure_ascii=False)) <= 18000


@pytest.mark.parametrize("claim,excerpt", [
    ("The remaining 50% to 60% require more work [1].", "40% to 50% can be captured."),
    ("The remaining 50% to 60% require more work [1].", "40-50 per cent can be captured."),
    ("The remainder is 60% [1].", "Capture covers 40%."),
])
def test_valid_complements_are_not_absent_values(claim, excerpt):
    assert not [f for f in quantity_flags(claim, {1: {"excerpt": excerpt}})
                if f["check_type"] in {"value", "unit", "precision"}]


@pytest.mark.parametrize("claim", ["The remaining 50% to 70% need work [1].", "Accuracy is 60% [1]."])
def test_complement_requires_correct_range_and_remainder_context(claim):
    assert any(f["check_type"] == "value" for f in quantity_flags(claim, {1: {"excerpt": "40% to 50% can be captured."}}))


def test_valid_complement_does_not_promote_a_forecast_to_actual():
    findings = quantity_flags("Observed remaining emissions were 60% [1].",
                              {1: {"excerpt": "Projected capture was 40%."}})
    assert any(f["check_type"] == "status" for f in findings)
    assert not any(f["check_type"] == "value" for f in findings)


TOPIC = "Carbon capture in heavy industry: capture efficiency, levelized cost"
AVIATION = {"url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12345", "title": "Airport aviation capture",
            "snippet": "Airports face costs of $59 billion.", "link_status": "ok"}


def test_educational_tiering_and_off_domain_ranking():
    assert search.authority_rank("https://www.bgs.ac.uk/discovering-geology/carbon-capture") == 2
    for path in ("education", "learn", "basics", "explainer", "what-is-capture"):
        assert search.authority_rank("https://institute.edu/" + path + "/capture") == 2
    assert search.off_domain_source(AVIATION, TOPIC)
    industrial = {"url": "https://primary.edu/paper", "title": "Cement CO2 removal study",
                  "snippet": "Capture rate was 90%. Capture cost was $80 per tonne CO2 avoided.", "link_status": "ok"}
    assert search.pillar_outcome_supported("capture efficiency", industrial, TOPIC)
    assert search.pillar_outcome_supported("levelized cost", industrial, TOPIC)
    assert curate([AVIATION, industrial], 5, TOPIC)[0]["url"] == industrial["url"]


@pytest.mark.parametrize("text", [
    "Capture efficiency matters to industries accounting for 40% of emissions.",
    "Capture efficiency depends on methane purity at 90%.",
    "The sector emits 40% of GHG, while capture efficiency needs study.",
])
def test_background_percentages_do_not_establish_capture_efficiency(text):
    assert not search.pillar_outcome_supported("capture efficiency", {"snippet": text}, TOPIC)


def test_final_five_require_numeric_pillar_and_backfill_off_domain(monkeypatch):
    initial = [{"url": f"https://institute{i}.edu/paper", "title": title,
                "snippet": "Capture efficiency matters. Industry accounts for 40% of emissions. Capture costs matter."}
               for i, title in enumerate(["Cement process chemistry", "Steel furnace materials", "Refinery energy policy",
                                          "Manufacturing logistics", "Carbon transport regulation"])] + [AVIATION]
    primary = {"url": "https://netl.doe.gov/cement", "title": "Cement removal pilot",
               "snippet": "Capture rate was 90%. Capture cost was $80 per tonne CO2 captured."}
    async def probe(*args):
        return "ok", {}
    monkeypatch.setattr(search, "_probe", probe)
    backfill = Mock(return_value=[primary])
    monkeypatch.setattr(main, "search_tavily_results", backfill)
    audit = {}
    checked = asyncio.run(main._check_with_backfill(TOPIC, initial.copy(), audit))
    chosen = curate(checked, 10, TOPIC)[:5]
    assert audit["backfill_query_ran"] and audit["pillar_backfill_queries"] == 2
    assert backfill.call_count == 2
    assert chosen[0]["url"] == primary["url"] and AVIATION["url"] not in {s["url"] for s in chosen}
    assert main._pillar_supported("capture efficiency", chosen, TOPIC)
    assert main._pillar_supported("levelized cost", chosen, TOPIC)


def test_coverage_uses_final_five_not_sixth_candidate(monkeypatch):
    rows = [{"url": f"https://source{i}.edu/paper", "title": f"Source {i}",
             "snippet": "Capture costs were $80 per tonne."} for i in range(5)]
    rows.append({"url": "https://unselected.edu/paper", "title": "Unselected capture trial",
                 "snippet": "Capture rate reached 90%."})
    async def checked(items, audit, **kwargs):
        audit.update(checked=len(items), ok=len(items))
        return [dict(row, link_status="ok") for row in items]
    monkeypatch.setattr(main, "check_candidates", checked)
    # Isolate the coverage gate from ranking: the sixth candidate is not selected.
    monkeypatch.setattr(main, "curate", lambda items, limit, topic: items[:limit])
    backfill = Mock(return_value=[])
    monkeypatch.setattr(main, "search_tavily_results", backfill)
    asyncio.run(main._check_with_backfill(TOPIC, rows, {}))
    backfill.assert_called_once()
    assert "capture efficiency" in backfill.call_args.args[0]


def test_html_dates_past_old_prefix_ignore_migration_and_modified():
    body = b"<html><head><title>Carbon policy</title></head><body>" + b" " * (110 * 1024)
    body += b'<p>Published 28 November 2018</p><meta name="govuk:first-published-at" content="2024-01-31">'
    body += b'<meta property="article:modified_time" content="2025-10-19"><meta name="govuk:primary-publishing-organisation" content="Department of Energy"></body></html>'
    assert len(body) > 96 * 1024 and search._PROBE_BYTES == 256 * 1024
    metadata = search._page_metadata(body[:search._PROBE_BYTES])
    assert publication_year(metadata) == "2018" and metadata["institution"] == "Department of Energy"
    assert publication_year(search._page_metadata(b'<meta name="govuk:first-published-at" content="2018-11-28"><meta name="govuk:updated-at" content="2025-01-01">')) == "2018"


def test_pdf_cover_date_beats_later_creation_timestamp():
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_creation_date(datetime(2019, 2, 27, tzinfo=timezone.utc)); pdf.add_page(); pdf.set_font("Helvetica", size=18)
    pdf.multi_cell(0, 10, "Carbon Capture: A Technology Assessment", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=12)
    for line in ("Updated November 5, 2013", "Congressional Research Service", "R41325"):
        pdf.multi_cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    data = bytes(pdf.output()).replace(b"startxref", b"%" + b"x" * (3 * 1024 * 1024) + b"\nstartxref")
    assert 2 * 1024 * 1024 < len(data) < search._PDF_PROBE_BYTES == 5 * 1024 * 1024
    metadata = search.first_page_metadata(data)
    assert metadata["title"] == "Carbon Capture: A Technology Assessment"
    assert publication_year(metadata) == "2013" and metadata["pdf_creation_date"].startswith("2019")
    assert metadata["institution"] == "Congressional Research Service"


def test_title_rejects_footnote_fragment_and_strips_site_suffix():
    title = "Other Carbon Capture: A Technology Assessment Congressional Research Service 82 SO2 concentrations as low as one part per million for some commercial amine-based systems.123 These data"
    assert search.clean_title(title, "", "# Carbon Capture: A Technology Assessment") == "Carbon Capture: A Technology Assessment"
    assert search.clean_title(title, "") == ""
    assert search.clean_title("Carbon deployment pathway - GOV.UK", "") == "Carbon deployment pathway"
    assert search.clean_title("Understanding carbon capture - British Geological Survey", "") == "Understanding carbon capture"
    assert search.clean_title("Evaluating GPT-4.1 in Clinical Workflows", "") == "Evaluating GPT-4.1 in Clinical Workflows"
