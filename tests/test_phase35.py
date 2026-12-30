"""Offline regressions for bounded repair, provenance and challenge handling."""
import asyncio
import json
from unittest.mock import Mock

import pytest

from backend.tasks import claim_verifier as verifier
from backend.tasks.crew_tasks import METHODOLOGY_RULES
from backend.tasks.quantity_checks import quantity_flags, undated_population_stat
from backend.tools import search_tools as search
from backend.tools.bibliography import bibtex_entry
from test_audit_regressions import Page, mock_pages
from test_phase34 import summary_record, mock_session, PUBMED_LOOKUP, PMID, URL


def year_flags(body):
    return [f for f in quantity_flags(body, {1: {"year": "2025", "excerpt": "Accuracy 90%."}})
            if f["check_type"] == "missing_publication_year"]


def test_publication_year_covers_entire_paragraph_and_each_table_row():
    assert not year_flags("Published in 2025, accuracy was 90% [1]. Findings were mixed [1].\nLimitations remain [1].")
    flags = year_flags("Accuracy was 90% [1]. Findings were mixed [1]. Limitations remain [1].")
    assert len(flags) == 1
    assert len(year_flags("Accuracy was 90% [1,\n 2].")) == 1
    assert len(year_flags("Accuracy was 90% [1].\n\nLimitations remain [1].")) == 2
    header = "| Dimension | Measured outcome | Scope and status | Source |\n|---|---|---|---|\n"
    assert not year_flags(header + "| Published 2025 | Accuracy 90% | Retrospective | [1] |")
    assert len(year_flags(header + "| Diagnosis | Accuracy 90% | Retrospective | [1] |")) == 1


@pytest.mark.parametrize("text", [
    "Accuracy was 77% against clinician comparators.",
    "Benefits in 77% of trials require workforce training.",
    "Emergency medicine national conference response was 84.6%.",
    "Around 50% of modern professionals work remotely.",
])
def test_outcomes_are_not_demographic_headcounts(text):
    assert not undated_population_stat(text)
    assert not verifier.local_flags(text + " [1].", {1: {"excerpt": text}})


@pytest.mark.parametrize("text", ["50 million workers live here.", "2.5 million residents live here.",
                                 "1,200 adults live here."])
def test_headcounts_still_require_measurement_dates(text):
    assert undated_population_stat(text)
    assert not undated_population_stat("In 2025, " + text)


def claim(sentence, issue="Scope inflation"):
    return verifier.Claim(sentence=sentence, cited_source=1, evidence_excerpt="Shared private evidence.", issue=issue)


def test_repair_shares_excerpts_prioritizes_material_and_caps_eight(monkeypatch):
    sentences = [f"Claim number {i} [1]." for i in range(12)]
    claims = [claim(s, "Include publication year 2025 for [1] in the paragraph.") for s in sentences[:-1]]
    claims.append(claim(sentences[-1], "Denominator and scope inflation"))
    body = " ".join(sentences)
    evidence = {1: {"year": "2025", "excerpt": "SHARED_EVIDENCE_ONCE", "tier": "Tier 1"}}
    captured = {}
    monkeypatch.setattr(verifier, "report_guardrail", lambda result, count: (True, result.raw))
    def ask(model, prompt, payload, *, validate_repair):
        captured.update(payload)
        assert len(prompt) + len(json.dumps(payload, ensure_ascii=False)) <= verifier.MAX_REPAIR_REQUEST_CHARS
        return validate_repair(json.dumps({"replacements": [e["sentence"] for e in payload["edits"]]}))
    monkeypatch.setattr(verifier, "_ask", ask)
    assert verifier._repair(body, claims, evidence) == body
    assert len(captured["edits"]) == 8
    assert captured["edits"][0]["sentence"] == sentences[-1]
    assert json.dumps(captured).count("SHARED_EVIDENCE_ONCE") == 1
    assert all(e["source_ids"] == [1] and "excerpts" not in e for e in captured["edits"])


def test_repair_budget_drops_lower_priority_spans_and_bounds_actual_payload():
    evidence = {i: {"excerpt": (f"Evidence source {i}. " * 120)[:1700]} for i in range(1, 9)}
    sentences = [("Long quoted claim " * 80) + str(i) + f" [{i}]." for i in evidence]
    claims = [verifier.Claim(sentence=s, cited_source=i, evidence_excerpt=evidence[i]["excerpt"], issue="Wrong scope")
              for i, s in enumerate(sentences, 1)]
    chosen, payload = verifier._repair_payload(" ".join(sentences), claims, evidence)
    assert 0 < len(chosen) < 8
    assert len(verifier.REPAIR_PROMPT) + len(json.dumps(payload, ensure_ascii=False)) <= 20000
    assert set(payload["sources"]) == {c.cited_source for c in chosen}


def test_material_finding_survives_merging_with_year_reminder():
    s = "Result [1]."
    reminders = [claim(s, "Include publication year 2025 for [1] in the paragraph.").model_dump(),
                 claim(s, "Causal overclaim").model_dump()]
    reminders += [claim(f"Reminder {i} [1].", "Include publication year 2025 for [1] in the paragraph.").model_dump()
                  for i in range(12)]
    assert verifier._repair_targets(reminders)[0].sentence == s


@pytest.mark.parametrize("stage", ["review", "repair", "recheck"])
def test_groq_json_rejection_falls_back_with_redacted_stage(monkeypatch, stage):
    monkeypatch.setenv("GROQ_API_KEY", "fixture-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-secret")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "gemini/gemini-3.5-flash-lite")
    class BadRequestError(RuntimeError):
        status_code = 400
        body = {"error": {"code": "json_validate_failed", "failed_generation": "private report"}}
    failure = BadRequestError("fixture-secret private report")
    repair = stage == "repair"
    response = '```json\n{"replacements":["Claim [1]."]}\n```' if repair else '{"score":9.2,"material_errors":[]}'
    transport = Mock(side_effect=[failure, response])
    monkeypatch.setattr(verifier, "_complete", transport)
    metadata = {"stage": stage, "failed_attempts": []}
    token = verifier._request.set(metadata)
    try:
        result = verifier._ask("groq/openai/gpt-oss-20b", verifier.REPAIR_PROMPT if repair else verifier.REVIEW_PROMPT,
                               {"report": "Claim [1].", "sources": {1: {"excerpt": "Approved evidence"}}},
                               validate_repair=verifier._response_object if repair else None)
    finally:
        verifier._request.reset(token)
    assert result["replacements"] if repair else result.score == 9.2
    assert transport.call_count == 2 and transport.call_args.args[0] == "gemini/gemini-3.5-flash-lite"
    attempt, = metadata["failed_attempts"]
    assert attempt["stage"] == stage and attempt["http_status"] == 400
    assert attempt["error_subtype"] == "json_validate_failed"
    assert "private report" not in json.dumps(metadata) and "fixture-secret" not in json.dumps(metadata)


@pytest.mark.parametrize("excerpt,expected", [
    ("[Primary Abstract | Year: 2026] A survey of clinicians.", True),
    ("Published in 2026. Data were collected in 2024.", True),
    ("Data were collected in 2024 and published in 2026.", True),
    ("Data collection occurred in 2026.", False),
    ("The study was conducted in 2026.", False),
    ("Participants were recruited between 2025 and 2026.", False),
    ("Data were collected from 2024 to 2027.", False),
])
def test_conduct_year_requires_collection_evidence(excerpt, expected):
    flags = quantity_flags("The study was conducted in 2026 [1].", {1: {"year": "2026", "excerpt": excerpt}})
    assert any(f["check_type"] == "conduct_publication_year" for f in flags) == expected
    assert not any(f["check_type"] == "conduct_publication_year" for f in
                   quantity_flags("The study was published in 2026 [1].", {1: {"year": "2026", "excerpt": excerpt}}))


def test_slide_deck_tiering_and_explicit_cover_metadata():
    url = "https://www.calpers.ca.gov/documents/202607-presentation-ai/download?inline="
    title = "The Impact of AI on Primary Care Doctors and Patients"
    assert search.authority_rank(url, title) == 2
    assert search.authority_rank("https://personal-blog.example/slides.pdf", "My presentation") == 3
    assert search.authority_rank("https://agency.gov/study.pdf", "Clinical presentation of symptoms") == 1
    assert search.authority_rank("https://pubmed.ncbi.nlm.nih.gov/40279517") == 1
    lines = ["A R T I F I C I A L I N T E L L I G E N C E I N H E A L T H C A R E",
             "The Impact of AI on Primary Care", "Doctors and Patients", "Promise and Peril",
             "Eric Schneider, MD, FACP", "California Public Employees Retirement System (CalPERS) Retreat",
             "July 14, 2026"]
    meta = search.pdf_heading_metadata(lines, [12, 28, 28, 18, 16, 14, 14])
    assert meta["author"] == "Eric Schneider" and "CalPERS" in meta["institution"]
    assert meta["publication_date"] == "July 14, 2026"
    bib = bibtex_entry({"url": url, "title": title, "citation_metadata": meta})
    assert "author = {Eric Schneider}" in bib and "institution = {California" in bib
    assert "year = {2026}" in bib and bib.startswith("@misc{")



def test_presentation_curation_retains_presenter_and_misc_entry(monkeypatch):
    async def probe(*args):
        return "ok", {"title": "The Impact of AI on Primary Care", "author": "Eric Schneider",
                      "institution": "CalPERS", "type": "presentation", "publication_date": "July 14, 2026"}
    monkeypatch.setattr(search, "_probe", probe)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://www.calpers.ca.gov/documents/presentation-ai/download", "snippet": "Clinical AI evidence"}]))
    assert row["citation_metadata"]["type"] == "presentation"
    assert row["citation_metadata"]["author"] == "Eric Schneider"
    assert search.authority_rank(row["url"], row["title"]) == 2
    assert bibtex_entry(row).startswith("@misc{")


def test_http203_cookie_challenge_preserves_pubmed_registry_lookup(monkeypatch):
    pages = {URL: {"HEAD": Page(203), "GET": Page(203, '<title>pubmed.ncbi.nlm.nih.gov</title>'
             '<h1>Cookies must be enabled</h1><p>Enable cookies and reload this page.</p>')}}
    mock_pages(monkeypatch, pages)
    async def registry(session, pmid):
        return await PUBMED_LOOKUP(mock_session(summary_record()), pmid)
    lookup = Mock(side_effect=registry)
    monkeypatch.setattr(search, "_lookup_pubmed", lookup)
    row, = asyncio.run(search.check_candidates([{"url": URL}]))
    assert row["link_status"] == "bot_blocked"
    assert row["citation_metadata"]["pmid"] == PMID
    assert row["citation_metadata"]["author"] and row["citation_metadata"]["doi"]
    lookup.assert_called_once()


def test_scope_rules_reach_writer_review_and_repair():
    for prompt in (METHODOLOGY_RULES, verifier.REVIEW_PROMPT, verifier.REPAIR_PROMPT):
        assert all(word in prompt for word in ("clinical-AI trials", "LLM applications", "trial endpoints",
                                               "data-collection year", "preprint", "presentation", "retrospective"))
