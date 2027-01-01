"""Phase 3.3 mechanical regressions using mocked providers, registries and temporary artifacts."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend import main
from backend.agents import crew_agents as agents
from backend.tasks import claim_verifier as verifier
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import crossref_metadata, crossref_title_metadata, source_doi
from backend.tools.publications import curate

# Captured before the autouse fixture replaces live registry transport.
TITLE_LOOKUP = search._lookup_title
GROQ = "groq/openai/gpt-oss-20b"
LITE = "gemini/gemini-3.5-flash-lite"
TITLE = "Hydrogen or batteries for grid storage? A net energy analysis"
DOI = "10.1039/c4ee04041d"


class ServerFailure(Exception):
    def __init__(self, status):
        self.status_code = status
        super().__init__("PRIVATE report and api-key must not be retained")


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("PLANNER_MODEL", GROQ)
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", LITE)


@pytest.mark.parametrize("stage", ["review", "repair", "recheck"])
@pytest.mark.parametrize("status", [500, 502, 503, 504, 599])
def test_all_server_errors_fallback_with_safe_stage_metadata(providers, monkeypatch, stage, status):
    reply = '{"score":10,"material_errors":[]}' if stage != "repair" else '{"replacements":["fixed"]}'
    complete = Mock(side_effect=[ServerFailure(status), reply])
    monkeypatch.setattr(verifier, "_complete", complete)
    metadata = {"stage": stage, "failed_attempts": []}
    token = verifier._request.set(metadata)
    try:
        if stage == "repair":
            result = verifier._ask(GROQ, verifier.REPAIR_PROMPT, {"edits": []},
                                   validate_repair=lambda raw: json.loads(raw)["replacements"][0])
            assert result == "fixed"
        else:
            result = verifier._ask(GROQ, verifier.REVIEW_PROMPT, {"report": "Draft", "sources": {}})
            assert result.score == 10
    finally:
        verifier._request.reset(token)
    assert [call.args[0] for call in complete.call_args_list] == [GROQ, LITE]
    failure, = metadata["failed_attempts"]
    assert failure["stage"] == stage and failure["http_status"] == status
    assert failure["error_subtype"] == "server_error"
    assert "PRIVATE" not in json.dumps(metadata) and "api-key" not in json.dumps(metadata)


def test_review_500_recovers_numeric_score(providers, monkeypatch):
    monkeypatch.setattr(verifier, "_complete", Mock(side_effect=[
        ServerFailure(500), '{"score":10,"material_errors":[]}']))
    body = "A qualitative finding [1]."
    result_body, review = verifier.verify_and_repair(body, [
        {"url": "https://example.edu/study", "snippet": "A qualitative finding."}])
    assert result_body == body
    assert review["review_status"] == "completed" and review["score"] == 10
    assert review["diagnostics"]["failed_attempts"][0]["http_status"] == 500


@pytest.mark.parametrize("name,status", [
    ("InternalServerError", 500), ("BadGateway", 502), ("ServiceUnavailable", 503)])
def test_named_server_errors_without_status(name, status):
    error = type(name, (Exception,), {})()
    assert agents.provider_error(error) == (status, "server_error")
    wrapped = RuntimeError("wrapper")
    wrapped.__cause__ = error
    assert agents._transient_reason(wrapped) == "server_error"


@pytest.mark.parametrize("url,root", [
    ("https://eureka.patsnap.com/report", "patsnap.com"),
    ("https://www.patsnap.com/blog", "patsnap.com"),
    ("https://lab.research.ac.uk/article", "research.ac.uk"),
    ("https://data.department.gov.uk/report", "department.gov.uk"),
    ("https://portal.agency.gov.in/report", "agency.gov.in"),
    ("https://research.monash.edu.au/paper", "monash.edu.au"),
])
def test_registrable_domains_offline(url, root):
    assert search.registrable_domain(url) == root


def test_vendor_root_dedup_and_tier_three_cap():
    vendors = [
        {"url": "https://www.patsnap.com/software", "title": "Vendor Innovation Brief", "link_status": "ok"},
        {"url": "https://eureka.patsnap.com/code", "title": "Developer Portfolio Assessment", "link_status": "ok"},
    ]
    assert len(curate(vendors, 10, topic="Software programming tools")) == 1
    strong = [{"url": f"https://{host}/paper", "title": title, "link_status": "ok"}
              for host, title in [("iea.org", "Battery trends"), ("nrel.gov", "Storage costs"),
                                  ("rand.org", "Regulatory incentives")]]
    weak = [{"url": f"https://news{i}.com/article", "title": title, "link_status": "ok"}
            for i, title in enumerate(["Electricity markets", "Mineral supply", "Grid dispatch"])]
    selected = curate(strong + weak, 10, topic="Energy storage")
    assert len(selected) == 4
    assert sum(search.authority_rank(row["url"]) == 3 for row in selected) == 1
    assert search.authority_rank("https://iea.org/reports") == 1
    assert search.authority_rank("https://nrel.gov/docs/report.pdf") == 1
    assert search.authority_rank("https://who.int/reports") == 1


@pytest.mark.parametrize("url,snippet", [
    ("https://www.johal.in/batteries", "Findings."),
    ("https://eureka.patsnap.com/report", "Findings."),
    ("https://eureka.other.com/report", "Findings."),
    ("https://example.org/batteries", "print(results)"),
    ("https://example.org/batteries", "def analyze(data):"),
    ("https://example.org/batteries", "import pandas as pd"),
    ("https://example.org/batteries", "import numpy as np"),
])
def test_weak_or_template_sources_rejected_for_empirical_topics(url, snippet):
    item = {"url": url, "title": "Battery storage evidence", "snippet": snippet}
    assert not curate([item], 10, topic="Grid-scale energy storage")
    assert not search.weak_empirical_source(item, "Python programming examples")


def test_pillar_backfill_uses_org_and_int_institutions(monkeypatch):
    initial = [{"url": f"https://{name}.edu/study", "title": title,
                "snippet": title + " reached 90%.", "link_status": "ok"}
               for name, title in [("alpha", "Efficiency"), ("beta", "Curtailment reduction"),
                                   ("gamma", "Storage sizing")]]
    added = {"url": "https://iea.org/report/batteries", "title": "Historical Battery Cost Declines",
             "snippet": "Cost declines from $100 to $80 per MWh in 2023.", "link_status": "ok"}
    async def checked(rows, audit, **kwargs):
        audit.update(checked=len(rows), ok=len(rows))
        return rows
    calls = Mock(return_value=[added])
    monkeypatch.setattr(main, "check_candidates", checked)
    monkeypatch.setattr(main, "search_tavily_results", calls)
    audit = {}
    rows = asyncio.run(main._check_with_backfill(
        "Grid storage: cost declines, efficiency, and curtailment reduction", initial, audit))
    calls.assert_called_once()
    assert "cost declines" in calls.call_args.args[0]
    assert {"iea.org", "irena.org", "who.int", "nrel.gov", "sciencedirect.com"} <= set(
        calls.call_args.kwargs["include_domains"])
    assert audit["backfill_query_yield"] == 1 and audit["pillar_backfill_queries"] == 1
    assert added in rows
    queries = main._parse_planner_queries("[]", "Grid storage: cost declines, efficiency, and curtailment reduction")
    assert len(queries) == 5
    for pillar in ("cost declines", "efficiency", "curtailment reduction"):
        assert any(pillar in query for query in queries[:3])


@pytest.mark.parametrize("prefix", ["for", "in", "from", "source", "reference"])
def test_issue_remapping_preserves_fraction(prefix):
    report = "Result [2]. Comparison [1]."
    review = {"flagged_claims": [{
        "sentence": "Result [2].", "cited_source": 2, "issue": f"Check {prefix} [2]; fraction [3574/3990]."}]}
    result, _ = main.compact_citations(report, [{"title": "One"}, {"title": "Two"}], review)
    assert result == "Result [1]. Comparison [2]."
    assert review["flagged_claims"][0]["issue"] == f"Check {prefix} [1]; fraction [3574/3990]."


def test_final_artifacts_match_database_after_compaction(monkeypatch, tmp_path):
    session = SimpleNamespace(status="writing", claim_verification=None)
    db = AsyncMock()
    db.add = Mock()
    db.get.return_value = session
    db.execute.return_value = Mock()
    db.execute.return_value.scalars.return_value.first.return_value = None
    context = AsyncMock()
    context.__aenter__.return_value = db
    monkeypatch.setattr(main, "AsyncSessionLocal", lambda: context)
    monkeypatch.setattr(main, "__file__", str(tmp_path / "backend/main.py"))
    writer = Mock()
    writer.run_writing_phase.return_value = "# Findings\n\nResult [2]. Comparison [1]."
    monkeypatch.setattr(main, "HierarchicalResearchCrew", lambda _: writer)
    monkeypatch.setattr(main, "with_model_fallback", lambda role, model, call, retry: call(model))
    def verify(body, sources):
        assert not (tmp_path / "output/session_140.md").exists()
        return body.replace("Result", "Reviewed result"), {}
    monkeypatch.setattr(main, "verify_and_repair", verify)
    sources = [{"url": f"https://example.edu/{name}", "title": name, "snippet": "Evidence."}
               for name in ["First primary study", "Second primary study"]]
    asyncio.run(main.run_writing_phase_task(140, "Study", sources))
    assert session.status == "completed"
    assert writer.run_writing_phase.call_args.args[2] is None
    final = (tmp_path / "output/session_140.md").read_text(encoding="utf-8")
    bib = (tmp_path / "output/session_140.bib").read_text(encoding="utf-8")
    assert final == session.final_report and "Reviewed result [1]" in final
    assert (tmp_path / "output/session_140.md").read_bytes() == session.final_report.encode("utf-8")
    assert final.count("## References") == 1
    assert final.index("1. [Second primary study]") < final.index("2. [First primary study]")
    assert bib.index("title = {Second primary study}") < bib.index("title = {First primary study}")
    assert not (tmp_path / "app/output/session_140.md").exists()


def test_artifact_failure_is_not_silently_accepted(monkeypatch, tmp_path):
    monkeypatch.setattr(main.os, "replace", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        main.save_final_artifacts(tmp_path / "session_140.md", "Draft", [])
    assert not list(tmp_path.iterdir())


def crossref_record(title=TITLE):
    return {"DOI": DOI, "title": [title], "author": [{"given": "Matthew A.", "family": "Pellow"}],
            "published": {"date-parts": [[2015]]}, "container-title": ["Energy & Environmental Science"],
            "type": "journal-article"}


def test_rsc_filename_registry_enrichment(monkeypatch):
    url = "https://sccs.stanford.edu/files/c4ee04041d_0.pdf"
    assert source_doi({"url": url}) == DOI
    async def probe(*args):
        return "ok", {}
    async def registry(session, doi, arxiv):
        assert doi == DOI and arxiv is None
        return crossref_metadata({"message": crossref_record()}, doi)
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup", registry)
    row, = asyncio.run(search.check_candidates([{"url": url, "title": TITLE, "snippet": "Efficiency 0.83."}]))
    bib = main.bibtex_entry(row)
    assert bib.startswith("@article{pellow_2015,")
    assert "doi = {10.1039/c4ee04041d}" in bib and "year = {2015}" in bib
    assert r"journal = {Energy \& Environmental Science}" in bib


def test_title_registry_requires_near_exact_match():
    data = {"message": {"items": [crossref_record("A very different paper about educational surveys")]}}
    assert not crossref_title_metadata(data, TITLE)
    data["message"]["items"].append(crossref_record())
    fields = crossref_title_metadata(data, TITLE)
    assert fields["doi"] == DOI and fields["publication_date"] == "2015"


def test_academic_pdf_without_doi_uses_bounded_title_lookup(monkeypatch):
    async def probe(*args):
        return "ok", {}
    lookup = Mock()
    async def registry(session, title):
        lookup(title)
        return crossref_title_metadata({"message": {"items": [crossref_record()]}}, title)
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup_title", registry)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://repository.example.edu/files/storage-analysis.pdf", "title": TITLE}]))
    lookup.assert_called_once_with(TITLE)
    assert row["citation_metadata"]["doi"] == DOI
    assert "year = {2015}" in main.bibtex_entry(row)


@pytest.mark.parametrize("claim", ["Observed curtailment abatements reached 34% [1].",
                                   "Empirical field deployment reduced curtailment by 34% [1]."])
def test_modeled_outcomes_not_observed(claim):
    evidence = {1: {"excerpt": "A two-stage stochastic programming simulation found modeled potential of 34%."}}
    assert any(flag["check_type"] == "modeled_as_observed" for flag in quantity_flags(claim, evidence))


@pytest.mark.parametrize("claim,excerpt", [
    ("Modeled curtailment abatements reached 34% [1].", "A stochastic model found 34%."),
    ("The results are modeled, not observed [1].", "A simulation found a benefit."),
    ("Observed weather data were model inputs [1].", "A stochastic simulation used historical weather data."),
    ("Observed curtailment fell 34% [1].", "Real-world trial field measurements showed 34%; simulation validated this."),
])
def test_modeled_observed_controls(claim, excerpt):
    assert not any(flag["check_type"] == "modeled_as_observed"
                   for flag in quantity_flags(claim, {1: {"excerpt": excerpt}}))


def test_crossref_title_transport_is_mocked_and_fail_soft():
    encoded = json.dumps({"message": {"items": [crossref_record()]}}).encode()
    response = SimpleNamespace(status=200, content=SimpleNamespace(
        readexactly=AsyncMock(side_effect=asyncio.IncompleteReadError(encoded, 256 * 1024))))
    context = AsyncMock()
    context.__aenter__.return_value = response
    session = Mock()
    session.request.return_value = context
    result = asyncio.run(TITLE_LOOKUP(session, TITLE))
    assert result["doi"] == DOI
    assert session.request.call_args.args[1].startswith("https://api.crossref.org/works?rows=3&query.title=")
    assert session.request.call_args.kwargs["allow_redirects"] is False
    response.status = 503
    assert asyncio.run(TITLE_LOOKUP(session, TITLE)) == {}


def test_title_lookup_timeout_keeps_snapshot(monkeypatch):
    async def probe(*args):
        return "ok", {}
    async def timeout(*args):
        raise asyncio.TimeoutError()
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup_title", timeout)
    row, = asyncio.run(search.check_candidates([{
        "url": "https://example.edu/files/storage.pdf", "title": TITLE, "snippet": "Search evidence."}]))
    assert row["snippet"] == "Search evidence." and row["citation_metadata"] == {}


def test_backfilled_pillar_survives_full_pool(monkeypatch):
    rows = [{"url": f"https://institute{i}.edu/paper", "title": f"Efficiency finding {i}",
             "snippet": "Efficiency reached 90%.", "link_status": "ok"} for i in range(10)]
    extra = {"url": "https://iea.org/report", "title": "Historical Cost Declines", "snippet": "Costs declined to $80 per MWh.",
             "link_status": "ok"}
    async def checked(candidates, audit, **kwargs):
        audit.update(checked=len(candidates), ok=len(candidates))
        return candidates
    monkeypatch.setattr(main, "check_candidates", checked)
    monkeypatch.setattr(main, "search_tavily_results", Mock(return_value=[extra]))
    topic = "Grid storage: efficiency, cost declines"
    result = asyncio.run(main._check_with_backfill(topic, rows, {}))
    assert extra["url"] in {row["url"] for row in curate(result, 10, topic)}


def test_dossier_preserves_explicit_coding_context(monkeypatch):
    url = "https://www.johal.in/python-analysis"
    meta = {"title": "Python implementation walkthrough", "snippet": "import pandas as pd", "link_status": "ok"}
    monkeypatch.setattr(main, "VERIFIED_SEARCH_SOURCES", {url: meta})
    monkeypatch.setattr(main, "VERIFIED_SEARCH_URLS", {url})
    monkeypatch.setattr(main, "search_pool", lambda: {url: meta})
    dossier = f"### Source 1: Python implementation walkthrough\n- **URL:** {url}\n- **Content:** import pandas as pd\n"
    assert main.parse_dossier_to_sources(140, dossier, topic="Python software examples")
    assert not main.parse_dossier_to_sources(140, dossier, topic="Grid storage")
