import asyncio
import json
from datetime import date
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.publications import curate


@pytest.mark.parametrize("metadata,expected", [
    ({"published_date": "18 May 2018", "snippet": "Published in 2020"}, "2018"),
    ({"url": "https://example.org/2019/06/review"}, "2019"),
    ({"snippet": "First published online: March 12, 2021. Follow-up in 2024."}, "2021"),
    ({"snippet": "During 2018, the study projected demand for 2030."}, None),
])
def test_bibtex_dates(metadata, expected):
    entry = main.bibtex_entry({"title": "Study", "citation_num": 2, "url": "https://example.org/study",
                               **metadata})
    assert f"Accessed: {date.today().isoformat()}" in entry
    if expected:
        assert f"year = {{{expected}}}" in entry
    else:
        assert "year =" not in entry


PROSE = "Atlas achieved fidelity greater than 95% [1]."
ROW = "| Atlas | <95% | [1] |"
BODY = PROSE + "\n\n| Device | Fidelity | Source |\n|---|---|---|\n" + ROW
EVIDENCE = "Atlas fidelity is above 95%."


@pytest.mark.parametrize("fixed", [True, False])
def test_comparator_reaches_one_repair_and_final_review(monkeypatch, fixed):
    answer = '{"score":10,"material_errors":[]}'
    replacement = ROW.replace("<", ">") if fixed else ROW
    ask = Mock(side_effect=[answer, json.dumps({"replacements": [replacement]}), answer])
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setattr(claim_verifier, "_complete", ask)
    # Isolate quantitative review from the report's independent word-count guardrail.
    monkeypatch.setattr(claim_verifier, "report_guardrail", lambda draft, _: (True, draft.raw))
    body, review = claim_verifier.verify_and_repair(BODY, [{"url": "https://example.edu", "snippet": EVIDENCE}])
    assert review["diagnostics"]["initial_warnings"]
    assert bool(review["diagnostics"]["final_warnings"]) != fixed
    edit, = ask.call_args_list[1].args[2]["edits"]
    assert edit["sentence"] == ROW and edit["excerpts"] == {1: EVIDENCE}
    assert "prose greater than 95%, table <95%" in edit["issue"]
    assert ask.call_count == 3 and body.endswith(replacement)
    assert review["diagnostics"]["review_status"] == ("completed" if fixed else "needs_review")
    assert any(f["check_type"] == "document_comparator" for f in review["flagged_claims"]) == (not fixed)


@pytest.mark.parametrize("prose,table,conflict", [
    ("no less than", "<", True), ("no more than", "<", False),
    ("more than", "<=", True), ("at least", "below", True), (">=", "up to", True),
    ("less than", "above", True), ("<", "greater than", True), ("<=", ">=", True), ("above", "at least", False),
])
def test_cross_document_bounds_independent_of_excerpt(prose, table, conflict):
    body = BODY.replace("greater than", prose).replace("<95%", table + " 95%")
    flags = quantity_flags(body, {1: {"excerpt": "Atlas was evaluated."}})
    assert bool(flags) == conflict


@pytest.mark.parametrize("body", [
    BODY.replace("| Atlas |", "| Boreal |"), BODY.replace("| Fidelity |", "| Accuracy |"),
    BODY.replace(ROW, ROW.replace("[1]", "[2]")),
    BODY.replace("| Atlas |", "| Atlas Ultra |"),
    BODY.replace("Atlas achieved", "In 2018 Atlas achieved").replace(ROW, ROW.replace("<95%", "<95% in 2021")),
])
def test_unrelated_measurements_are_not_cross_checked(body):
    assert not quantity_flags(body, {i: {"excerpt": "Study results."} for i in (1, 2)})


@pytest.mark.parametrize("host", [
    "arxiv.org", "www.nature.com", "www.science.org", "ieeexplore.ieee.org", "dl.acm.org",
    "pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "research.cam.ac.uk", "mit.edu",
    "energy.gov", "pib.gov.in",
])
def test_primary_domains(host):
    assert search.authority_rank(f"https://{host}/article") == 1


@pytest.mark.parametrize("host", ["absorb.md", "scribehow.com", "wifitalents.com", "startupstash.com", "linkedin.com"])
def test_blocked_hosts_at_curation_and_approval(host):
    url = f"https://NEWS.{host.upper()}./story"
    assert search.blocked_url(url)
    assert curate([{"url": url, "title": "Overview"}], 10) == []


def test_reserved_queries():
    queries = main._parse_planner_queries(json.dumps(["a", "b", "c", "d", "e"]), "robotics")
    assert len(queries) == 5
    assert "robotics primary study technical paper" in queries
    assert "robotics official institutional release data" in queries


@pytest.mark.parametrize("destination", ["https://paperguide.ai/", "/?utm_source=review", "/products/assistant", "https://blog.absorb.md/story"])
def test_crawl_redirect_stays_excluded_during_refill(monkeypatch, tmp_path, destination):
    url = "https://paperguide.ai/blog/original-article"
    keep = "https://example.edu/paper"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TAVILY_API_KEY", "fixture")
    monkeypatch.setenv("APIFY_API_TOKEN", "fixture")
    monkeypatch.setattr(main, "_run_planner", lambda _: "[]")
    monkeypatch.setattr(main, "TOKEN_SAVER_MODE", True)
    for module in (main, search):
        monkeypatch.setattr(module, "VERIFIED_SEARCH_URLS", set())
        monkeypatch.setattr(module, "VERIFIED_SEARCH_SOURCES", {})

    def post(endpoint, *, json, **kwargs):
        response = Mock(status_code=200)
        if endpoint.endswith("/search"):
            response.json.return_value = {"results": [
                {"url": url, "title": "Review of imaging devices", "content": "Review findings."},
                {"url": keep, "title": "Primary experimental results", "content": "Fidelity above 95%.",
                 "published_date": "2018-04-11"},
            ]}
        else:
            src = json["startUrls"][0]["url"]
            response.json.return_value = [{"url": src, "crawl": {"loadedUrl": destination if src == url
                                           else "https://example.edu/publications/full-paper"}, "text": "Evidence."}]
        return response

    monkeypatch.setattr(search.requests, "post", post)
    with search.apify_session():
        dossier = asyncio.run(main._run_research_phase_token_saver("optics"))
        chosen = main.parse_dossier_to_sources(1, dossier)
        assert [s.url for s in chosen] == [keep]
        assert chosen[0].publication_year == "2018"
        assert url not in dossier


def test_observed_listings_and_bound_dropped_from_table():
    text = "The 2,122 listings across >70 sites indicated operational acceleration of 117% [1]."
    excerpt = "Sites listed 2,122 victims across more than 70 sites, 117% above Q1 2024."
    assert not quantity_flags(text, {1: {"excerpt": excerpt}})
    row = "| Arrests | 47 overseas suspects | [1] |"
    findings = quantity_flags(row, {1: {"excerpt": "Over 47 overseas suspects were arrested."}})
    assert findings[0]["check_type"] == "dropped_bound"


def test_forecast_growth_contradiction():
    claim = "Costs rise to $13.82T by 2028 before reaching $12.2T by 2031, implying annual growth [1]."
    assert any(f["check_type"] == "forecast_path" for f in quantity_flags(claim, {1: {"excerpt": claim}}))


def test_heading_license_and_authority():
    text = "## Board responsibility\nConstruction 24%\n" + "Unrelated background. " * 20
    assert "Board responsibility: Construction 24%" in search.extract_key_sentences(text, "", 65)
    assert search.clean_title("The terms and conditions of the Creative Commons Attribution (CC BY)",
                              "https://example.org/cm311.pdf", "# Extended Evaluation of Cybersecurity Tools") == "Extended Evaluation of Cybersecurity Tools"
    assert search.authority_rank("https://onlinedegrees.example.edu/study") == 3
    assert search.authority_rank("https://example.edu", "47 Cybersecurity Statistics and Facts") == 3


def test_release_precedes_update(monkeypatch):
    source = {"url": "https://example.org/release", "citation_num": 1, "title": "Report",
              "snippet": "Updated: 2027-01-02. Released: 2026-07-09"}
    assert "year = {2026}" in main.bibtex_entry(source)
    monkeypatch.setenv("BUILD_COMMIT", "abcdef012")
    assert main.build_commit() == "abcdef012"


@pytest.mark.parametrize("header", ["## Related papers:", "## Similar papers"])
def test_recommendations_excluded_before_scoring(header):
    page = f"# Study\nGrowth rate of 1.87.\n{header}\nUnrelated accuracy was 99%.\n## Limitations\nSmall sample."
    result = search.extract_key_sentences(page, "accuracy")
    assert "1.87" in result and "Small sample." in result
    assert header not in result and "99%" not in result


def test_hosted_paper_repositories_have_lower_priority():
    for host in ("www.academia.edu", "researchgate.net"):
        assert search.authority_rank("https://" + host) > search.authority_rank("https://example.edu")


def test_duplicate_title_prefix():
    assert search.clean_title("Factsheet Details:Factsheet Details | PIB", "https://pib.gov.in/") == "Factsheet Details | PIB"
    assert search.clean_title("Economic outlook: Forecast assumptions", "https://example.org") == "Economic outlook: Forecast assumptions"


@pytest.mark.parametrize("path,year", [
    ("example.org/chatgpt-24-april-2023_ext.pdf", "2023"),
    ("example.org/ICACIN_2024_Camera_Ready_Paper_32.pdf", "2024"),
    ("arxiv.org/html/2601.15163v1", "2026"),
    ("arxiv.org/html/2601.12345", "2026"),
    ("arxiv.org/abs/2509.12345", "2025"),
    ("arxiv.org/pdf/2303.1234.pdf", "2023"),
    ("arxiv.org/pdf/2413.12345", None),
    ("example.com/html/2601.15163v1", None),
    ("example.org/projections-for-2030.pdf", None),
])
def test_url_publication_year(path, year):
    assert main.publication_year({"url": "https://" + path}) == year


def test_camera_ready_paragraph_is_not_a_title():
    fragment = ("The key contributions of this research are out-lined as follows: \u2022 "
                "Benchmarking Optimal LLM Fine-Tuning Techniques: This study will sys-tematically evaluate methods")
    url = "https://repository.edu/domain-adaptation-for-public-services.pdf"
    assert search.clean_title(fragment, url, fragment) == "Domain Adaptation For Public Services"
    assert search.clean_title(fragment, url, fragment + "\n# Measuring Public Service Quality") == "Measuring Public Service Quality"
