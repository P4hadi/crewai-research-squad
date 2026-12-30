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
    assert edit["sentence"] == ROW and edit["source_ids"] == [1]
    assert ask.call_args_list[1].args[2]["sources"][1]["excerpt"] == EVIDENCE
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
    monkeypatch.setattr(main, "search_tavily_results", lambda _, **kwargs: rows)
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
    assert bib.startswith("@" + entry + "{effects_ai,")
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
    assert preprint.startswith("@misc{survey_robotics_2026,") and "eprint = {2605.01268}" in preprint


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
                session = database.ResearchSession(topic="Public services",
                    claim_verification={"diagnostics": {"liveness_summary": {"checked": 3, "backfilled": 1}}})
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
                stored = await db.get(database.ResearchSession, session_id)
                assert stored.claim_verification["diagnostics"]["liveness_summary"]["backfilled"] == 1
                bib = main.bibtex_entry(tasks.tasks[0].args[2][0])
                assert "@article{kim_2017," in bib and "journal = {Public Health}" in bib
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize("html,expected", [
    ("<title>Temporarily Offline</title>", "unreachable_transient"),
    ("<h1>Service Temporarily Unavailable</h1>", "unreachable_transient"),
    ("Under Maintenance", "unreachable_transient"),
    ("Site is currently unavailable", "unreachable_transient"),
    ("<title>Just a moment...</title>", "bot_blocked"),
    ("Enable JavaScript and cookies", "bot_blocked"),
    ("<h1>Access Denied</h1>", "bot_blocked"),
    ("Checking your browser", "bot_blocked"),
])
def test_success_http_interstitials(monkeypatch, html, expected):
    url = "https://example.edu/assessment"
    mock_pages(monkeypatch, {url: {"HEAD": Page(), "GET": Page(200, html)}})
    candidate, = asyncio.run(search.check_candidates([{"url": url, "title": "Academic assessment reform"}]))
    assert candidate["link_status"] == expected
    assert candidate["title"] == "Academic assessment reform"


def test_offline_skipped_and_audit_saved(monkeypatch, tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from backend.database_async import Base, ResearchSession, Source
    from sqlalchemy import select

    urls = ["https://" + domain + "/study" for domain in ("offline.edu", "lost.edu", "healthy.gov", "backup.edu")]
    mock_pages(monkeypatch, {
        urls[0]: {"HEAD": Page(), "GET": Page(200, "<title>Temporarily Offline</title>")},
        urls[1]: {"HEAD": Page(410)},
        urls[2]: {"HEAD": Page(), "GET": Page(200, "<title>Defence budget allocations</title>")},
        urls[3]: {"HEAD": Page(), "GET": Page(200, "<title>National employment projections</title>")},
    })
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main, "TOKEN_SAVER_MODE", True)
    monkeypatch.setattr(main, "TARGET_SOURCES", 2)
    monkeypatch.setattr(main, "_run_planner", lambda _: "[]")
    monkeypatch.delenv("APIFY_API_TOKEN", raising=False)
    monkeypatch.setattr(main, "VERIFIED_SEARCH_SOURCES", {})
    monkeypatch.setattr(main, "VERIFIED_SEARCH_URLS", set())
    rows = [dict(url=url, title=f"Evidence on {domain}", domain=domain, snippet="Study data", query="test")
            for url in urls for domain in [url.split("/")[2]]]
    monkeypatch.setattr(main, "search_tavily_results", lambda _, **kwargs: rows)

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(main, "AsyncSessionLocal", factory)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with factory() as db:
                db.add(ResearchSession(id=32, topic="Study"))
                await db.commit()
            await main.run_research_phase_task(32, "Study")
            async with factory() as db:
                session = await db.get(ResearchSession, 32)
                summary = session.claim_verification["diagnostics"]["liveness_summary"]
                assert summary["checked"] == 4 and summary["dropped_dead"] == 1
                assert summary["outage_skipped"] == 1 and summary["backfilled"] == 2
                assert summary["ok"] == 2 and summary["bot_blocked"] == 0
                assert set((await db.scalars(select(Source.url))).all()) == set(urls[2:])
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize("label", [
    "Temporarily Offline", "Policy Report", "Key Takeaways", "MWEN paper template",
    "ISEDJ 22 (3)", "Information Systems Education Journal (ISEDJ) 22 (3)",
    "Sbe20", "However, a significant portion of this budget is directed toward pension costs.",
    "The ability of artificial intelligence to predict decisions is a complex matter.",
])
def test_noise_cannot_become_a_reference(label):
    url = "https://example.edu/article/academic-integrity-and-learning.pdf"
    assert search.clean_title(label, url, "# Evaluation of Academic Integrity") == "Evaluation of Academic Integrity"
    assert search.clean_title(label, url) == "Academic Integrity And Learning"


@pytest.mark.parametrize("suffix", [" | Discover Computing", " \u2013 South Asian Voices", " - News18",
                                    " : Occupational Outlook Handbook: : U.S. Bureau of Labor Statistics"])
def test_suffixes(suffix):
    assert search.clean_title("Assessing graduate skills" + suffix, "https://example.edu/") == "Assessing graduate skills"


def test_first_page_heading_precedes_filename(monkeypatch):
    from types import SimpleNamespace
    import pdfminer.high_level
    import pdfminer.layout
    from unittest.mock import Mock

    lines = ["MWEN paper template", "Information Systems Education Journal (ISEDJ) 22 (3)",
             "Data Analytics Position Description Analysis", "By Ada Smith", "Published: May 2024", "Abstract"]
    box = Mock(spec=pdfminer.layout.LTTextContainer)
    box.__iter__ = Mock(return_value=iter([SimpleNamespace(get_text=lambda line=l: line) for l in lines]))
    monkeypatch.setattr(pdfminer.high_level, "extract_pages", lambda *a, **kw: iter([[box]]))
    tags = search.first_page_metadata(b"%PDF-1.4")
    assert tags["title"] == lines[2]
    assert tags["author"] == "Ada Smith" and tags["publication_date"] == "May 2024"


def test_citation_tags_and_linked_data_complement_each_other():
    meta = search._page_metadata(b"""
    <title>Key Takeaways</title>
    <meta name="citation_title" content="AI and Evaluation | Discover Computing">
    <meta name="citation_author" content="Taylor Wu">
    <meta name="citation_publication_date" content="2025/11/21">
    <meta name="citation_doi" content="10.1007/test-2025">
    <meta name="citation_publisher" content="PubMed Central (PMC)">
    <script type="application/ld+json">{"@graph":[{"@type":"ScholarlyArticle",
      "isPartOf":{"@type":"Periodical","name":"Testing Science"},
      "author":{"name":"Incorrect secondary author"}}]}</script>
    """)
    entry = main.bibtex_entry({"url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC42", **meta})
    assert entry.startswith("@article{wu_2025,")
    assert "author = {Taylor Wu}" in entry and "journal = {Testing Science}" in entry
    assert "doi = {10.1007/test-2025}" in entry and "publisher =" not in entry
    assert "Discover Computing" not in entry
    report = search._page_metadata(b"""<script type="application/ld+json">
        {"@type":"Report","headline":"National labour force trends","datePublished":"2021-05-12",
         "publisher":{"name":"Survey Institute"},"author":[{"name":"Jane Chu"}]}</script>""")
    bib = main.bibtex_entry({"url":"https://example.edu/report", **report})
    assert bib.startswith("@techreport{chu_2021,") and "institution = {Survey Institute}" in bib


@pytest.mark.parametrize("identifier,endpoint,payload,expected", [
    ("https://link.springer.com/article/10.1007/test.doi", "https://api.crossref.org/works/10.1007/test.doi",
     '{"message":{"DOI":"10.1007/test.doi","type":"journal-article","author":[{"given":"Ana","family":"Diaz"}],'
     '"title":["Workforce Development and MBSE"],"published":{"date-parts":[[2024,6]]},'
     '"container-title":["Systems Journal"]}}',
     ["@article{diaz_2024,", "doi = {10.1007/test.doi}", "journal = {Systems Journal}", "author = {Ana Diaz}", "{MBSE}"]),
    ("https://arxiv.org/pdf/2604.26655", "https://export.arxiv.org/api/query?id_list=2604.26655",
     '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2604.26655v1</id>'
     '<title>Software Engineering and Hiring</title><author><name>Kay Wu</name></author>'
     '<published>2026-04-27T10:00:00Z</published></entry></feed>',
     ["@misc{wu_2026,", "eprint = {2604.26655}", "author = {Kay Wu}", "Software Engineering and Hiring"]),
])
def test_registry_metadata_flows_to_export(monkeypatch, identifier, endpoint, payload, expected):
    def request(self, method, url, **kwargs):
        assert not kwargs["allow_redirects"]
        if url == identifier:
            return Page(403)
        assert url == endpoint and method == "GET"
        return Page(200, payload)

    monkeypatch.setattr(search.aiohttp.ClientSession, "request", request)
    source, = asyncio.run(search.check_candidates([{"url": identifier, "title": "MWEN paper template"}]))
    bib = main.bibtex_entry(source)
    assert all(token in bib for token in expected), bib
    assert source["link_status"] == "bot_blocked"
    if "arxiv" in identifier:
        assert "journal =" not in bib and "doi =" not in bib


def test_registry_failure_keeps_approved_source(monkeypatch):
    monkeypatch.setattr(search.aiohttp.ClientSession, "request", lambda *a, **kw: Page(503))
    item, = asyncio.run(search.check_candidates([{"url":"https://doi.org/10.1186/example",
                                                "title":"Research on SIPRI and MoD procurement"}]))
    entry = main.bibtex_entry(item)
    assert "author =" not in entry and "year =" not in entry and "journal =" not in entry
    assert "doi = {10.1186/example}" in entry


def test_keys_and_acronyms():
    words = ["MBSE", "ISEDJ", "O*NET", "SIPRI", "PIB", "REFLECT", "ICC", "MoD", "FY"]
    entry = main.bibtex_entry({"title":"Data about " + " ".join(words), "url":"https://example.org"})
    assert all("{" + word + "}" in entry for word in words)
    assert not entry.startswith("@misc{data,")


def test_registry_timeout_does_not_discard_snapshot(monkeypatch):
    async def timeout(*args):
        raise asyncio.TimeoutError

    monkeypatch.setattr(search, "_lookup", timeout)
    mock_pages(monkeypatch, {"https://doi.org/10.1057/example": {"HEAD": Page(403)}})
    entry, = asyncio.run(search.check_candidates([{"url": "https://doi.org/10.1057/example",
                                                 "title": "Technology policy and planning", "year": 2021}]))
    assert entry["link_status"] == "bot_blocked"
    assert entry["citation_metadata"]["publication_date"] == "2021"
    assert entry["citation_metadata"]["doi"] == "10.1057/example"
    assert "author" not in entry["citation_metadata"]


def test_misleading_navigation_does_not_replace_actual_title():
    meta = search._page_metadata(b"""<title>AI in a changing world</title>
        <article><p>More than half of respondents said access denied errors interrupt training.</p></article>""")
    assert meta["title"] == "AI in a changing world"


@pytest.mark.parametrize("url", [
    "https://ar5iv.labs.arxiv.org/html/2412.02166",
    "https://export.arxiv.org/abs/2412.02166v2",
])
def test_mirror_arxiv_lookup_and_title(monkeypatch, url):
    async def probe(session, requested):
        return "ok", {"title": "[2412.02166] Student Learning With AI"}

    async def lookup(session, doi, identifier):
        assert identifier == "2412.02166" and doi is None
        return {"author": "Mira Park", "publication_date": "2024-12-03",
                "title": "Student Learning With AI"}

    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup", lookup)
    row, = asyncio.run(search.check_candidates([{"url": url}]))
    bib = main.bibtex_entry(row)
    assert "author = {Mira Park}" in bib and "year = {2024}" in bib
    assert "eprint = {2412.02166}" in bib and row["title"] == "Student Learning With AI"
    assert search.clean_title("[2412.02166] Student Learning With AI", url) == row["title"]


def test_heading_wrapping_masthead_and_agency_years():
    masthead = "Journal of Education in Science, Environment and Health Volume 12, Issue 2, 2026 "
    title = "Conditional Effects on Student Learning"
    assert search.clean_title(masthead + title, "") == title
    assert search.pdf_heading_metadata([masthead + title, "Abstract"])["title"] == title
    lines = ["How Remote Work Is", "Reshaping the Economy", "Taylor Green", "Abstract"]
    assert search.pdf_heading_metadata(lines)["title"] == "How Remote Work Is Reshaping the Economy"
    assert search.pdf_heading_metadata(lines, [16, 16, 11, 10])["title"] == "How Remote Work Is Reshaping the Economy"
    assert not search.clean_title(lines[0], "")
    assert main.publication_year({"url": "https://agency.gov/files/ERP-2025.pdf"}) == "2025"
    assert main.publication_year({"url": "https://agency.gov/notices/2024/work"}) == "2024"


def test_institutional_backfill_before_secondary(monkeypatch):
    def item(url, title):
        return {"url": url, "title": title, "snippet": "Observed outcomes."}

    async def online(session, url):
        return "ok", {}

    weak = [item("https://research.mental-momentum.ai/work", "Generated workplace findings"),
            item("https://example.com/zh-CN/remote-work-statistics-complete-guide", "Remote work roundup")]
    primary = [item(f"https://{name}.edu/work", f"{name} policy") for name in
               ("Agriculture", "Labor", "Software", "Banking", "Physics")]
    assert all(search.authority_rank(row["url"]) > 3 for row in weak)
    assert not curate(weak, 10)
    search_call = Mock(return_value=primary + weak)
    monkeypatch.setattr(search, "_probe", online)
    monkeypatch.setattr(main, "search_tavily_results", search_call)
    audit = {}
    rows = asyncio.run(main._check_with_backfill("work", weak + primary[:2], audit))
    assert len(curate(rows, 10)) == 5
    assert audit["checked"] == 7
    asyncio.run(main._check_with_backfill("work", primary, {}))
    search_call.assert_called_once()
    assert "iea.org" in search_call.call_args.kwargs["include_domains"]
