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
    monkeypatch.setattr(claim_verifier, "_ask", ask)
    # Isolate quantitative review from the report's independent word-count guardrail.
    monkeypatch.setattr(claim_verifier, "report_guardrail", lambda draft, _: (True, draft.raw))
    body, review = claim_verifier.verify_and_repair(BODY, [{"url": "https://example.edu", "snippet": EVIDENCE}])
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
