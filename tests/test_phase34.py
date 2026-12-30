"""Offline fixtures for PMID metadata, outcome coverage and clean repair prose."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks import crew_tasks
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import publication_year, pubmed_identifier, pubmed_summary_metadata

PMID = "40691306"
DOI = "10.1038/s41562-025-02259-6"
TITLE = "Work time reduction via a 4-day workweek finds improvements in workers' well-being"
URL = "https://pubmed.ncbi.nlm.nih.gov/" + PMID
PUBMED_LOOKUP = search._lookup_pubmed


def summary_record():
    return {"result": {"uids": [PMID], PMID: {
        "uid": PMID, "title": TITLE, "authors": [{"name": "Fan W"}, {"name": "Schor JB"}],
        "epubdate": "2025 Jul 21", "pubdate": "2025 Oct", "fulljournalname": "Nature Human Behaviour",
        "articleids": [{"idtype": "pubmed", "value": PMID}, {"idtype": "doi", "value": DOI}],
    }}}


def mock_session(data, status=200):
    encoded = json.dumps(data).encode()
    response = SimpleNamespace(status=status, content=SimpleNamespace(
        readexactly=AsyncMock(side_effect=asyncio.IncompleteReadError(encoded, 256 * 1024))))
    context = AsyncMock()
    context.__aenter__.return_value = response
    session = Mock()
    session.request.return_value = context
    return session


def test_ncbi_transport_uses_validated_identifier_only():
    session = mock_session(summary_record())
    metadata = asyncio.run(PUBMED_LOOKUP(session, PMID))
    assert metadata["author"] == "Fan, W and Schor, JB"
    assert metadata["journal"] == "Nature Human Behaviour" and metadata["doi"] == DOI
    assert publication_year(metadata) == "2025"
    request = session.request.call_args
    assert request.args[1] == "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id=40691306&retmode=json"
    assert request.kwargs["allow_redirects"] is False
    assert not asyncio.run(PUBMED_LOOKUP(session, "40691306&evil=1"))
    assert not asyncio.run(PUBMED_LOOKUP(mock_session({}, status=503), PMID))


@pytest.mark.parametrize("status", ["ok", "bot_blocked"])
def test_pubmed_title_and_bibliography_recovered(monkeypatch, status):
    async def probe(*args):
        return status, {}
    async def registry(session, pmid):
        assert pmid == PMID
        return pubmed_summary_metadata(summary_record(), pmid)
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup_pubmed", registry)
    monkeypatch.setattr(search, "_lookup", AsyncMock(return_value={}))
    row, = asyncio.run(search.check_candidates([{
        "url": URL, "title": "pubmed.ncbi.nlm.nih.gov", "snippet": "# " + TITLE + "\nAbstract findings."}]))
    assert row["title"] == TITLE and row["link_status"] == status
    assert row["citation_metadata"]["pmid"] == PMID
    bib = main.bibtex_entry(row)
    assert bib.startswith("@article{fan_2025,")
    for field in ("year = {2025}", "author = {Fan, W and Schor, JB}",
                  "journal = {Nature Human Behaviour}", "doi = {" + DOI + "}"):
        assert field in bib


def test_pubmed_rejects_wrong_article_and_uses_title_fallback(monkeypatch):
    wrong = summary_record()
    wrong["result"][PMID]["uid"] = "12345"
    assert not pubmed_summary_metadata(wrong, PMID)
    assert pubmed_identifier({"url": URL + "/?download=1"}) == PMID
    assert not pubmed_identifier({"url": "https://pubmed.ncbi.nlm.nih.gov.example.org/40691306"})
    async def probe(*args):
        return "bot_blocked", {}
    async def unavailable(*args):
        raise asyncio.TimeoutError()
    title_lookup = AsyncMock(return_value=pubmed_summary_metadata(summary_record(), PMID))
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup_pubmed", unavailable)
    monkeypatch.setattr(search, "_lookup_title", title_lookup)
    row, = asyncio.run(search.check_candidates([{
        "url": URL, "title": "pubmed.ncbi.nlm.nih.gov", "snippet": "# " + TITLE + "\nResults."}]))
    assert row["title"] == TITLE and row["citation_metadata"]["doi"] == DOI
    assert title_lookup.call_args.args[1] == TITLE


@pytest.mark.parametrize("bad", [
    "pubmed.ncbi.nlm.nih.gov", "www.example.org",
    "The Honorable Guy Guzzone Chairman, Senate Budget Committee",
    "3 W. Miller Senate Office Building Annapolis, MD 21401",
])
def test_invalid_titles_use_genuine_heading(bad):
    assert search.clean_title(bad, URL, "# " + TITLE) == TITLE
    assert search.clean_title(bad, "") == ""


LETTER = [
    "The Honorable Guy Guzzone", "Chairman, Senate Budget and Taxation Committee",
    "3 W. Miller Senate Office Building", "Annapolis, MD 21401",
    "RE: Final Report on Implementing a Four-Day Workweek Program - 2023 JCR",
    "Dear Chairmen Guzzone and Barnes,",
    "The Maryland Department of Labor (MDL) is pleased to transmit this report.",
]


@pytest.mark.parametrize("prefix", ["RE:", "Subject:"])
def test_cover_letter_subject_and_document_year(prefix):
    lines = LETTER.copy()
    lines[4] = lines[4].replace("RE:", prefix)
    metadata = search.pdf_heading_metadata(lines, [12] * len(lines))
    assert metadata["title"] == "Final Report on Implementing a Four-Day Workweek Program - 2023 JCR"
    assert metadata["institution"] == "Maryland Department of Labor"
    assert metadata["document_year"] == "2023" and metadata["year_provenance"] == "document_title"


def test_real_pdf_creation_provenance_and_report_type(monkeypatch):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_creation_date(datetime(2023, 12, 12, tzinfo=timezone.utc))
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in LETTER:
        pdf.multi_cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    metadata = search.first_page_metadata(bytes(pdf.output()))
    assert metadata["pdf_creation_date"] == "2023-12-12"
    async def probe(*args):
        return "ok", metadata
    monkeypatch.setattr(search, "_probe", probe)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://mgaleg.maryland.gov/cmte_testimony/2024/letter.pdf",
        "title": "The Honorable Guy Guzzone", "snippet": "Report findings."}]))
    bib = main.bibtex_entry(row)
    assert bib.startswith("@techreport{")
    assert "year = {2023}" in bib and "year = {2024}" not in bib
    assert "institution = {Maryland Department of Labor}" in bib
    assert row["citation_metadata"]["year_provenance"] == "document_title"


def test_creation_date_fallback_never_takes_upload_year(monkeypatch):
    async def probe(*args):
        return "ok", {"title": "Agency Workforce Feasibility Report", "institution": "Department of Labor",
                      "pdf_creation_date": "2023-12-12"}
    monkeypatch.setattr(search, "_probe", probe)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://agency.gov/uploads/2024/report.pdf", "title": "Agency Workforce Feasibility Report"}]))
    assert publication_year(row["citation_metadata"]) == "2023"
    assert row["citation_metadata"]["year_provenance"] == "pdf_creation_date"


@pytest.mark.parametrize("url", [
    "https://www.bc.edu/bc-web/bcnews/nation-world-society/study.html",
    "https://research.example.edu/news/story", "https://example.edu/press/study",
    "https://university.ac.uk/stories/study", "https://faculty.edu/blog/work",
    "https://news.stanford.edu/2026/12/study",
])
def test_university_news_below_primary_papers(url):
    assert search.authority_rank(url) == 2
    assert search.authority_rank("https://arxiv.org/abs/2612.19423") == 1


def test_pillar_retention_synonyms_and_policy_distinction():
    for endpoint in ("57% decline in staff departures", "57% lower turnover", "57% fewer resignations",
                     "57% less attrition", "57% fewer quits"):
        assert search.pillar_matches("worker retention", endpoint)
    assert not search.pillar_matches("worker retention", "92% employer policy continuation")
    assert not search.pillar_matches("worker retention", "92% retention of the model")
    assert search.pillar_matches("cost declines", "Battery price was $100/kWh; CAPEX fell.")


def test_requested_retention_survives_long_snippet_and_abstract():
    methods = "Methods: N=2900 employees across 61 companies were surveyed."
    retained = "Results: Staff departures declined by 57% over the trial period."
    # Deliberately place the requested outcome after many distracting numeric facts.
    text = methods + " " + "Employees reported 71% lower burnout and 39% lower stress. " * 80 + retained
    excerpt = search.extract_key_sentences(text, "worker retention", max_chars=400)
    assert retained in excerpt
    abstract = search.grounded_excerpt(text, "", "2023", "worker retention")
    assert retained in abstract and methods in abstract and len(abstract) <= 1700


def test_multiple_requested_outcomes_reserved():
    text = ("Context about workloads and the policy. " * 50 +
            "Output rose by 3%. Burnout fell by 71%. Staff departures fell by 57%.")
    result = search.extract_key_sentences(text, "Workweek: productivity, burnout, and worker retention", max_chars=250)
    assert all(value in result for value in ("3%", "71%", "57%"))


def test_topic_context_reaches_approved_snapshot(monkeypatch):
    text = "Results: Burnout improved by 71%. " * 80 + "Staff departures declined by 57%."
    async def probe(*args):
        return "ok", {"abstract": text}
    monkeypatch.setattr(search, "_probe", probe)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://example.edu/paper", "title": "A Workforce Trial", "query": "burnout",
        "snippet": "Pilot summary."}], topic="worker retention"))
    assert "Staff departures declined by 57%" in row["snippet"]


@pytest.mark.parametrize("sentence", [
    "Coaching aimed to eliminate bureaucratic waste [1].",
    "Teams eliminate redundant administrative overhead [1].",
    "Managers eliminate unnecessary meetings [1].",
])
def test_procedural_elimination_is_not_causal_proof(sentence):
    assert not any(flag["check_type"] == "causal_overclaim"
                   for flag in quantity_flags(sentence, {1: {"excerpt": "A survey reported associations."}}))


@pytest.mark.parametrize("outcome", ["bias", "risk", "errors", "burnout"])
def test_scientific_elimination_still_flagged(outcome):
    sentence = f"The intervention eliminates {outcome} [1]."
    assert any(flag["check_type"] == "causal_overclaim"
               for flag in quantity_flags(sentence, {1: {"excerpt": "A cross-sectional survey."}}))


def test_percent_format_normalizes_without_repair_call():
    assert crew_tasks.normalize_percentages("92 percent, 71 percent and 0.5 percent") == "92%, 71% and 0.5%"
    assert crew_tasks.normalize_percentages("2 percentage points") == "2 percentage points"
    flags = quantity_flags("92 percent of employers continued [1].", {1: {"excerpt": "92% of employers continued."}})
    assert any(flag["check_type"] == "percentage_format" for flag in flags)
    assert not quantity_flags("92% of employers continued [1].", {1: {"excerpt": "92% of employers continued."}})


def test_repair_strips_stray_markers_and_normalizes_percent(monkeypatch):
    original = "The study reported 92% [1]."
    claim = verifier.Claim(sentence=original, cited_source=1, evidence_excerpt="Evidence", issue="Clarify.")
    monkeypatch.setattr(verifier, "report_guardrail", lambda output, count: (True, output.raw))
    revised = verifier._apply_repair(original, [claim], 1, [
        "The Icelandic Study\u00b9 reported 92 percent [1]."])
    assert revised == "The Icelandic Study reported 92% [1]."
    assert crew_tasks.strip_prose_footnotes("Area 2 m\u00b2, volume 3 cm\u00b3, study\u00b2.") == "Area 2 m\u00b2, volume 3 cm\u00b3, study."


def test_bare_source_remapping_is_single_pass():
    review = {"flagged_claims": [{"sentence": "Result [2].", "cited_source": 2,
        "issue": "Source 2 and source 3, for [2], source [3]; [3574/3990]."}]}
    body, _ = main.compact_citations("Result [2]. Comparison [3].", [{}, {}, {}], review)
    assert body == "Result [1]. Comparison [2]."
    assert review["flagged_claims"][0]["issue"] == "Source 1 and source 2, for [1], source [2]; [3574/3990]."


def test_methodology_rules_reach_writer_reviewer_and_repair(monkeypatch):
    factory = object.__new__(crew_tasks.ResearchCrewTasks)
    factory.report_config = {"report_writing_task": {"description": "Write.", "expected_output": "Markdown"}}
    monkeypatch.setattr(crew_tasks, "Task", lambda **kwargs: kwargs)
    writer = factory.report_writing_task(None, None)["description"]
    for prompt in (writer, verifier.REVIEW_PROMPT, verifier.REPAIR_PROMPT):
        prompt = " ".join(prompt.split())
        for term in ("Employee retention", "policy continuation", "git/repository", "dose-response",
                     "Non-significance", 'never "92 percent"'):
            assert term in prompt
    assert "parenthetical glosses" in verifier.REPAIR_PROMPT


def test_replay_reports_formatting_without_relabeled_factual_errors():
    from eval_runs.replay_checks import replay
    formats = set()
    _, _, wrong, _, _ = replay("iter_3", format_lines=formats)
    assert 24 in formats and not wrong


def test_report_period_is_not_a_unique_publication_year():
    fields = search.pdf_heading_metadata(["Subject: Final Report on the 2023-2024 Workforce Trial", "Introduction"])
    assert "document_year" not in fields


def test_dates_do_not_displace_measured_results():
    text = ("Screening in Punjab took place on February 12, 2023. " * 30
            + "Results: sensitivity was 93.3%, but 38% of images were ungradable.")
    result = search.extract_key_sentences(text, "Punjab screening February 12 2023", max_chars=95)
    assert "93.3%" in result and "38%" in result and len(result) <= 95


@pytest.mark.parametrize("use_context", [False, True])
def test_first_search_compression_uses_full_topic(monkeypatch, use_context):
    monkeypatch.setenv("TAVILY_API_KEY", "fixture")
    content = ("Productivity rose by 1%. " * 120
               + "Burnout fell by 71%. Staff departures fell by 57%.")
    response = Mock()
    response.json.return_value = {"results": [{
        "url": "https://example.edu/trial", "title": "Workforce Trial", "content": content}]}
    monkeypatch.setattr(search.requests, "post", Mock(return_value=response))
    topic = "Workweek: productivity, burnout, and worker retention"
    with search.apify_session():
        if use_context:
            with search.research_topic(topic):
                row, = search.search_tavily_results("productivity")
        else:
            row, = search.search_tavily_results("productivity", topic=topic)
    assert "57%" in row["snippet"] and "71%" in row["snippet"]
    assert not search._research_topic.get()
