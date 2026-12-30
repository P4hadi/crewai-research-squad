"""Offline publication grounding and study-level regression fixtures."""
import asyncio
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import arxiv_identifier, arxiv_metadata, crossref_metadata
from backend.tools.publications import curate


async def transient(*args):
    return "unreachable_transient", {}


def test_mirror_primary_abstract_and_registry(monkeypatch):
    url = "https://axi.lims.ac.uk/paper/2402.08430"
    assert arxiv_identifier({"url": url}) == "2402.08430"
    feed = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <id>https://arxiv.org/abs/2402.08430v1</id><title>Investigating Copilot Prompt Features</title>
    <published>2024-02-13</published><author><name>Daniel Fagadau</name></author>
    <summary>We tested 200 Java methods. Examples mattered.</summary>
    <journal_ref>ICPC 2024</journal_ref></entry></feed>"""

    async def lookup(session, doi, arxiv):
        assert not doi and arxiv == "2402.08430"
        return arxiv_metadata(feed, arxiv)

    monkeypatch.setattr(search, "_probe", transient)
    monkeypatch.setattr(search, "_lookup", lookup)
    row, = asyncio.run(search.check_candidates([{
        "url": url, "title": "Placeholder", "snippet": "Prompt study. 93% match Other authors found nonsense."}]))
    assert row["title"] == "Investigating Copilot Prompt Features"
    assert row["snippet"].startswith("[Primary Abstract | Year: 2024] We tested 200")
    assert "Prompt study" in row["snippet"] and "match" not in row["snippet"]
    assert "abstract" not in row["citation_metadata"]
    bib = main.bibtex_entry(row)
    assert bib.startswith("@inproceedings{fagadau_2024,")
    assert "booktitle = {ICPC 2024}" in bib and "author = {Daniel Fagadau}" in bib


def test_ojs_pdf_recovers_publication_from_same_article(monkeypatch):
    root = "https://cspub-ijcisim.org/index.php/ijcisim/article/"
    url = root + "download/5434/4496/11775"
    title = "Productivity Gains versus Code Quality and Security Risk"
    page = f"""<meta name="citation_title" content="{title}">
    <meta name="citation_author" content="Rishu Roy"><meta name="citation_publication_date" content="2026/09/02">
    <meta name="citation_journal_title" content="Systems Journal">
    <meta name="citation_doi" content="10.70917/ijcisim-2026-5434">
    <meta name="citation_abstract" content="We analyzed 1240 commits.">"""

    async def probe(session, target):
        if target == url:
            return await transient()
        assert target == root + "view/5434"
        return "ok", search._page_metadata(page.encode())

    monkeypatch.setattr(search, "_probe", probe)
    row, = asyncio.run(search.check_candidates([{"url": url, "title": "Productivity Gains versus Code"}]))
    assert row["title"] == title
    assert row["snippet"].startswith("[Primary Abstract | Year: 2026] We analyzed")
    assert row["url"] == root + "view/5434" and row["link_status"] == "ok"
    bib = main.bibtex_entry(row)
    assert bib.startswith("@article{roy_2026,") and "journal = {Systems Journal}" in bib
    assert "doi = {10.70917/ijcisim-2026-5434}" in bib


def test_registry_and_pdf_conclusions_survive_budget():
    record = {"message": {"type": "proceedings-article", "container-title": ["ICSE"],
                          "abstract": "<jats:p>We studied code.</jats:p>", "DOI": "10.1234/test"}}
    assert not crossref_metadata(record, "10.1234/wrong")
    meta = crossref_metadata(record, "10.1234/test")
    assert meta["venue"] == "ICSE"
    assert "We studied code." in search.grounded_excerpt(meta["abstract"], "", 2026)
    assert main.bibtex_entry(dict(meta, url="https://example.org", title="Data on AI Coding")).startswith("@inproceedings{")
    pdf = search.pdf_heading_metadata(["An Experiment on Software Quality", "Abstract", "We studied Java.",
                                       "Keywords: AI", "More text."])
    assert pdf["abstract"] == "We studied Java."
    snippet = search.grounded_excerpt("Motivation. " * 250 + "Results: No significant difference in phase two.",
                                      "Related work: 26% higher.", 2026)
    assert len(snippet) <= search.WRITER_SNIPPET_CHARS and "No significant difference" in snippet


@pytest.mark.parametrize("marker", ["Recommended articles", "Related articles", "People also read", "93% match"])
def test_sidebar_boundary(marker):
    assert search.clean_snippet("Study findings.\n" + marker + "\nUnrelated finding.") == "Study findings."


def test_primary_threshold_and_yield(monkeypatch):
    assert search.authority_rank("https://software.ac.uk/blog/example") == 2
    assert search.authority_rank("https://research.example.edu/blog/post") == 2
    assert search.authority_rank("https://link.springer.com/article/10.1007/example") == 1
    assert search.authority_rank("https://arxiv.org/abs/2402.08430") == 1
    rows = [{"url": f"https://{name}.edu/article", "title": name}
            for name in ("Cartography", "Digestive health", "Workforce skills", "Supply chains", "Coding assistants")]
    extra = {"url": "https://example.gov/paper", "title": "Telecommunications evidence"}

    async def probe(session, url):
        return await transient() if url == rows[-1]["url"] else ("ok", {})

    search_call = Mock(return_value=[extra, extra, rows[0]])
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(main, "search_tavily_results", search_call)
    audit = {}
    selected = curate(asyncio.run(main._check_with_backfill("study", rows, audit)), 10)
    assert audit["backfill_query_ran"] and audit["backfill_query_yield"] == 1
    assert len(selected) == 5 and all(row["link_status"] == "ok" for row in selected)
    search_call.assert_called_once()


def test_year_scope_and_duplicate_cohort():
    evidence = {2: {"year": 2026, "excerpt": "26% more completed tasks, 13.5% more commits."},
                3: {"excerpt": "26% more tasks per week."}}
    report = """More tasks were completed [2].

| Dimension | Measured outcome | Scope and status | Source |
| --- | --- | --- | --- |
| Activity volume | 26% more completed tasks, 13.5% more commits | Three firms | [2] |
| Throughput | 26% more tasks per week | Two to eight months | [3] |"""
    flags = quantity_flags(report, evidence)
    assert [f["check_type"] for f in flags] == [
        "missing_publication_year", "missing_publication_year", "duplicate_table_outcome"]
    assert flags[-1]["cited_source"] == 3
    corrected = report.replace("More tasks", "In 2026 more tasks").replace("Three firms", "2026, three firms")
    assert not quantity_flags(corrected.replace("26% more tasks per week", "26% greater retention"), evidence)


@pytest.mark.parametrize("tag", ["citation_abstract", "description"])
def test_landing_abstract_precedes_secondary_evidence(monkeypatch, tag):
    document = f"""<meta name="citation_title" content="The downstream experiment">
    <meta name="citation_author" content="Taylor Jones">
    <meta name="citation_publication_date" content="2026/06/09">
    <meta name="{tag}" content="N=151. Phase 2 showed no significant difference in quality.">"""

    async def online(*args):
        return "ok", search._page_metadata(document.encode())

    monkeypatch.setattr(search, "_probe", online)
    item, = asyncio.run(search.check_candidates([{
        "url": "https://research.edu/paper/other", "snippet": "Related Work: Earlier teams reported 26%."}]))
    assert item["snippet"].startswith("[Primary Abstract | Year: 2026] N=151.")
    assert item["snippet"].index("no significant difference") < item["snippet"].index("26%")
    monkeypatch.setattr(search, "_apify_scrape", Mock(side_effect=AssertionError("unexpected fetch")))
    assert search.enrich_snippet(item["url"], "study", item["snippet"]) == item["snippet"]


def test_unavailable_abstract_keeps_only_clean_search_content(monkeypatch):
    async def timeout(*args):
        raise asyncio.TimeoutError

    monkeypatch.setattr(search, "_probe", transient)
    monkeypatch.setattr(search, "_lookup", timeout)
    source, = asyncio.run(search.check_candidates([{
        "url": "https://example.org/paper/2402.08430",
        "snippet": "Result. ## Other title 93% match Sidebar blurb."}]))
    assert source["snippet"] == "Result."
    assert arxiv_identifier({"url": "https://example.org/paper/2402.08430/recommendations"}) is None


def test_crossref_proceedings_and_generic_keys():
    record = {"message": {"DOI": "10.1234/demo", "type": "proceedings-article",
                          "title": ["Generative AI for Web Testing"],
                          "author": [{"given": "Ada", "family": "West"}],
                          "published": {"date-parts": [[2025]]}, "container-title": ["ICSE"]}}
    bib = main.bibtex_entry({"url": "https://doi.org/10.1234/demo", "title": "Sample",
                             **crossref_metadata(record, "10.1234/demo")})
    assert bib.startswith("@inproceedings{west_2025,") and "booktitle = {ICSE}" in bib
    for term in ("Is", "Generative", "Analyzing", "Key", "Data"):
        bib = main.bibtex_entry({"url": "https://example.org/", "title": term + " Software Quality", "year": 2024})
        assert bib.startswith("@misc{software_quality_2024,")


def test_scope_requires_publication_year_not_measurement_date():
    excerpt = "[Primary Abstract | Year: 2026] Measured in 2024. Accuracy reached 90%."
    evidence = {1: {"excerpt": excerpt}}
    header = "| Dimension | Measured outcome | Scope and status | Source |\n| --- | --- | --- | --- |\n"
    row = "| Accuracy | 90% | 2024, N=151 | [1] |"
    findings = quantity_flags(header + row, evidence)
    assert any(f["check_type"] == "missing_publication_year" for f in findings)
    fixed = header + row.replace("2024,", "Published 2026, measured 2024,")
    assert not quantity_flags(fixed, evidence)
    assert not quantity_flags("Published in 2026.\nAccuracy reached 90% [1].", evidence)
    assert not quantity_flags("Unknown sample [2].", {2: {"excerpt": "No year recorded."}})


def test_no_extra_query_for_five_healthy_sources(monkeypatch):
    async def online(*args):
        return "ok", {}

    monkeypatch.setattr(search, "_probe", online)
    call = Mock(side_effect=AssertionError("unexpected query"))
    monkeypatch.setattr(main, "search_tavily_results", call)
    audit = {}
    rows = [dict(url=f"https://{subject}.edu/full", title=subject)
            for subject in ("Economics", "Statistics", "Literature", "Agriculture", "Physics")]
    asyncio.run(main._check_with_backfill("topic", rows, audit))
    call.assert_not_called()
    assert not audit["backfill_query_ran"] and audit["backfill_query_yield"] == 0


@pytest.mark.parametrize("mirror", [
    "https://ar5iv.labs.arxiv.org/html/2402.08430",
    "https://export.arxiv.org/pdf/2402.08430.pdf",
    "https://other.example/paper/2402.08430v3",
])
def test_identifier_variants(mirror):
    assert arxiv_identifier({"url": mirror}) == "2402.08430"


def test_same_value_opposite_trends_and_metadata_year():
    evidence = {1: {"excerpt": "Retention fell by 26%.", "citation_metadata": {"year": 2024}},
                2: {"excerpt": "Retention rose by 26%.", "publication_year": 2026}}
    report = """| Dimension | Measured outcome | Scope and status | Source |
| --- | --- | --- | --- |
| Retention | Retention fell by 26% | 2024, cohort A | [1] |
| Retention | Retention rose by 26% | 2026, cohort B | [2] |"""
    assert not quantity_flags(report, evidence)
    missing = quantity_flags(report.replace("2024,", "2026,").replace("rose", "fell"), evidence)
    assert {item["check_type"] for item in missing} >= {"duplicate_table_outcome", "missing_publication_year"}


def test_protected_writer_and_verifier_instructions():
    from backend.tasks import claim_verifier
    prompt = claim_verifier.REVIEW_PROMPT.lower()
    assert "cohort" in prompt and "null" in prompt and "related work" in prompt
    evidence = main.writer_evidence([{"citation_num": 1, "title": "A Study", "url": "https://example.org",
                                    "author": "Doe and Smith", "publication_year": 2026,
                                    "snippet": "Measured in 2024."}], "gemini/mock")
    assert "publication year: 2026" in evidence and "Measured in 2024" in evidence
    assert "Doe" in evidence


def test_long_abstract_retains_null_endpoint_and_budget():
    text = "We recruited 150 participants. " + "Detailed background. " * 125
    text += "Results: Phase 2 found no significant maintainability difference. " + "Secondary detail. " * 36
    text += "Conclusions: uncertainty remains."
    entry = search.grounded_excerpt(text, "Earlier work reported a 26% gain.", 2026)
    assert entry.startswith("[Primary Abstract | Year: 2026] We recruited 150")
    assert "no significant maintainability difference" in entry
    assert "uncertainty remains." in entry and len(entry) <= search.WRITER_SNIPPET_CHARS


def test_unrelated_ojs_page_is_not_a_publication(monkeypatch):
    async def probe(session, target):
        if "/view/" in target:
            return "ok", {"title": "Journal Login Form"}
        return "ok", {"title": "The Institutional Study of Technical Debt"}

    monkeypatch.setattr(search, "_probe", probe)
    url = "https://journals.example.org/article/download/123/456"
    row, = asyncio.run(search.check_candidates([{"url": url}]))
    assert row["title"] == "The Institutional Study of Technical Debt"
    assert row["url"] == url
