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
    async def online(session, url):
        return "ok", {}
    monkeypatch.setattr(search, "_probe", online)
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


class Page:
    def __init__(self, status=200, html="", headers=None):
        self.status = status
        self.headers = headers or {}
        self.content_type = "text/html"
        self.html = html

    async def __aenter__(self):
        self.content = asyncio.StreamReader()
        self.content.feed_data(self.html.encode())
        self.content.feed_eof()
        return self

    async def __aexit__(self, *args):
        pass


def mock_pages(monkeypatch, pages):
    calls = []

    def request(session, method, url, **kwargs):
        assert "Mozilla" in session.headers["User-Agent"]
        assert kwargs["allow_redirects"] is False
        calls.append((method, url))
        if method == "GET":
            assert kwargs["headers"]["Range"].startswith("bytes=0-")
        answer = pages[url][method]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(search.aiohttp.ClientSession, "request", request)
    return calls


def test_preapproval_probe_and_refill(monkeypatch, tmp_path):
    import socket

    urls = ["https://" + host + "/study" for host in (
        "old.gov", "nist.gov", "deleted.edu", "missing.edu", "link.springer.com",
        "ieeexplore.ieee.org", "pubmed.ncbi.nlm.nih.gov", "agency.gov", "pewresearch.org")]
    pages = dict(zip(urls, [
        {"HEAD": Page(404)}, {"HEAD": Page(), "GET": Page(200, "<h1>Sorry, we cannot find that page</h1>")},
        {"HEAD": Page(410)}, {"HEAD": socket.gaierror("NXDOMAIN")},
        {"HEAD": Page(503)}, {"HEAD": Page(403)},
        {"HEAD": Page(405), "GET": Page(206, '<meta name="citation_publication_date" content="2021-11-01">'
                                          '<meta name="citation_journal_title" content="The Journal">'
                                          '<meta name="citation_author" content="Ada Doe">')},
        {"HEAD": Page(429)}, {"HEAD": Page(), "GET": Page(200, "<h1>Survey results</h1>")},
    ]))
    calls = mock_pages(monkeypatch, pages)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main, "TARGET_SOURCES", 5)
    monkeypatch.setattr(main, "TOKEN_SAVER_MODE", True)
    monkeypatch.setattr(main, "_run_planner", lambda _: "[]")
    monkeypatch.delenv("APIFY_API_TOKEN", raising=False)
    titles = ["Remote work", "Engineering", "Migration", "Supply chains", "Market effects",
              "Medical imaging", "Molecular pathways", "Infrastructure", "Education and policy"]
    rows = [dict(url=u, title=t, domain=u.split("/")[2], snippet="Study findings.", query="research")
            for u, t in zip(urls, titles)]
    monkeypatch.setattr(main, "search_tavily_results", lambda _: rows)
    monkeypatch.setattr(main, "VERIFIED_SEARCH_SOURCES", {})
    monkeypatch.setattr(main, "VERIFIED_SEARCH_URLS", set())
    with search.apify_session():
        dossier = asyncio.run(main._run_research_phase_token_saver("research"))
        chosen = {row.url: row for row in main.parse_dossier_to_sources(31, dossier)}
    assert set(chosen) == set(urls[4:])
    assert chosen[urls[4]].link_status == "unreachable_transient"
    assert chosen[urls[5]].link_status == chosen[urls[7]].link_status == "bot_blocked"
    assert chosen[urls[6]].link_status == chosen[urls[8]].link_status == "ok"
    assert chosen[urls[6]].publication_year == "2021"
    assert chosen[urls[6]].citation_metadata["author"] == "Ada Doe"
    assert ("GET", urls[1]) in calls and ("GET", urls[6]) in calls


@pytest.mark.parametrize("message", ["404 Not Found", "Page not found", "Sorry, we cannot find that page"])
def test_missing_page_markers(message):
    assert search._page_metadata(f"<title>{message}</title>".encode()) is None


def test_publisher_tags_and_bibtex():
    tags = search._page_metadata(b"""
      <meta name="citation_author" content="Alex Doe">
      <meta name="citation_author" content="Sam Jones">
      <meta name="citation_publication_date" content="2022/06/01">
      <meta name="citation_doi" content="https://doi.org/10.1007/s00123-022-00345-6">
      <meta name="citation_journal_title" content="Science &amp; Health">
    """)
    source = {"url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234", "citation_metadata": tags,
              "title": "AI for LLMs and TikTok", "citation_num": 1}
    used = set()
    bib = main.bibtex_entry(source, used)
    assert bib.startswith("@article{doe_2022,")
    assert "title = {{AI} for {LLMs} and {TikTok}}" in bib
    assert r"journal = {Science \& Health}" in bib
    assert "author = {Alex Doe and Sam Jones}" in bib
    assert "year = {2022}" in bib and "doi = {10.1007/s00123-022-00345-6}" in bib
    assert main.bibtex_entry(source, used).startswith("@article{doe_2022_2,")


def test_identifier_and_filename_priority():
    url = "https://www.nature.com/articles/s41599-024-02675-5"
    bib = main.bibtex_entry({"url": url, "title": "Study of public services"})
    assert "doi = {10.1057/s41599-024-02675-5}" in bib and "year = {2024}" in bib
    assert main.publication_year({"url": "https://example.edu/2024/04/g-Remote-Mentoring-Pfund-et-al-2021.pdf"}) == "2021"
    assert main.publication_year({"url": "https://example.edu/2024/04/publication.pdf"}) is None
    assert main.publication_year({"snippet": "arXiv:2605.01268"}) == "2026"
    assert main.publication_year({"url": "https://example.edu/projections-for-2031"}) is None


@pytest.mark.parametrize("kind,entry", [("Doctoral dissertation", "phdthesis"), ("Master's thesis", "mastersthesis"),
                                         ("Working paper", "techreport"), ("Web page", "misc")])
def test_thesis_report_and_unidentified_types(kind, entry):
    bib = main.bibtex_entry({"url": "https://repository.example.edu/etd/554", "title": "The Effects of AI",
                             "type": kind, "institution": "Example University"})
    assert bib.startswith("@" + entry + "{effects,")
    assert "year =" not in bib
    if entry.endswith("thesis"):
        assert "school = {Example University}" in bib


@pytest.mark.parametrize("title,expected", [
    ("News consumption survey | Reuters Institute for the Study of Journalism", "News consumption survey"),
    ("Media and learning | Humanities and Social Sciences Communications", "Media and learning"),
    ("[PDF] THE POWER OF PROXIMITY TO COWORKERS 1", "The Power Of Proximity To Coworkers"),
    ("[PDF] THE POWER OF PROXIMITY TO COWORKERS 1 - Amanda Pallais", "The Power Of Proximity To Coworkers"),
    ("Item - Local News in Context - University - Figshare", "Local News in Context"),
    ("Economic outlook | ScienceDirect", "Economic outlook"),
    ("Future of GDP | Luminate", "Future of GDP"),
    ("Machine learning | Springer Nature Link", "Machine learning"),
])
def test_site_decoration_removed(title, expected):
    assert search.clean_title(title, "https://example.edu/slug") == expected


@pytest.mark.parametrize("end", ["in", "of", "for", "fostering", "including"])
def test_partial_pdf_sentence_uses_heading(end):
    incomplete = "The ability of mentors to guide others is critical " + end
    assert search.clean_title(incomplete, "https://example.edu/report", incomplete + "\n# Remote Research Mentoring") == "Remote Research Mentoring"


@pytest.mark.parametrize("host", ["thewrap.com", "variety.com", "mashable.com", "businessinsider.com"])
def test_survey_publisher_outranks_roundup(host):
    assert search.authority_rank("https://www." + host + "/article") == 3
    assert search.authority_rank("https://pewresearch.org/survey") == 1
    assert search.authority_rank("https://reutersinstitute.politics.ox.ac.uk/study") == 1


def test_timeout_and_private_redirect(monkeypatch):
    timeout = "https://example.edu/temporarily-busy"
    private = "https://example.edu/redirect"
    calls = mock_pages(monkeypatch, {
        timeout: {"HEAD": asyncio.TimeoutError()},
        private: {"HEAD": Page(302, headers={"Location": "http://127.0.0.1/internal"})},
    })
    source, = asyncio.run(search.check_candidates([
        {"url": timeout, "title": "Study of health systems"},
        {"url": private, "title": "Health care and remote access"},
    ]))
    assert source["link_status"] == "unreachable_transient"
    assert len(calls) == 2


def test_arxiv_and_springer_citations():
    article = main.bibtex_entry({"title": "Workplace Policy", "url": "https://link.springer.com/article/10.1007/s12345-024-12345-6"})
    assert article.startswith("@article{") and "doi = {10.1007/s12345-024-12345-6}" in article
    preprint = main.bibtex_entry({"title": "A Survey of Robotics", "url": "https://arxiv.org/abs/2605.01268"})
    assert preprint.startswith("@misc{survey_2026,") and "eprint = {2605.01268}" in preprint


def test_clean_titles_preserve_acronyms_and_numbered_studies():
    label = "AI, LLM, LLMs, GDP, EU, US, UK, SAEM, MCP, NIST, COVID-19 and TikTok"
    bib = main.bibtex_entry({"title": label, "url": "https://example.org/paper"})
    for item in label.replace(" and ", ", ").split(", "):
        assert "{" + item + "}" in bib
    assert search.clean_title("Clinical evidence 3", "https://example.edu/paper") == "Clinical evidence 3"


def test_approval_preserves_link_and_bibliography_after_restart(monkeypatch):
    from fastapi import BackgroundTasks
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from backend import database_async as database
    from backend.models import SourceApprove

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        monkeypatch.setattr(database, "async_engine", engine)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("CREATE TABLE sources (id INTEGER PRIMARY KEY, session_id INTEGER, "
                                        "title TEXT, snippet TEXT, url TEXT, status TEXT)"))
            await database.init_db()
            await database.init_db()
            async with AsyncSession(engine, expire_on_commit=False) as db:
                session = database.ResearchSession(topic="Public services")
                db.add(session)
                await db.flush()
                row = database.Source(session_id=session.id, title="Studying public health",
                                      url="https://example.edu/research", snippet="Findings",
                                      publication_year="2017", link_status="bot_blocked",
                                      citation_metadata={"author": "Alex Kim", "journal": "Public Health"})
                db.add(row)
                await db.commit()
                session_id, source_id = session.id, row.id
            async with AsyncSession(engine, expire_on_commit=False) as db:
                tasks = BackgroundTasks()
                pending, = await main.get_sources(session_id, db)
                assert pending.link_status == "bot_blocked" and pending.citation_metadata["author"] == "Alex Kim"
                selected = SourceApprove(approved_source_ids=[source_id], rejected_source_ids=[])
                await main.approve_sources(session_id, selected, tasks, db)
                bib = main.bibtex_entry(tasks.tasks[0].args[2][0])
                assert "@article{kim_2017," in bib and "journal = {Public Health}" in bib
        finally:
            await engine.dispose()

    asyncio.run(scenario())
