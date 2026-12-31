"""Offline tests for measurement provenance and mixed repair batches."""
import asyncio
import json
from unittest.mock import Mock

import pytest

from backend.tasks import claim_verifier as review
from backend.tasks.crew_tasks import METHODOLOGY_RULES
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import evidence_type, bibtex_entry, publication_year
from test_phase34 import mock_session

LOOKUP = search._lookup_title
IEEE = "https://ieeexplore.ieee.org/document/9928413"
TITLE = "Techno Economic Modeling for Agrivoltaics: Can Agrivoltaics Be More Profitable Than Ground Mounted PV?"


@pytest.mark.parametrize("bad", ["A 2026 study reports sunlight [2].", "Costs rose [3].",
                                  "Output fell\u00b9 [2].", "", None, "# New section [2]."])
def test_independent_edits(monkeypatch, bad):
    original = "Costs rose [1]. Output fell [2]."
    claims = [review.Claim(sentence=sentence, cited_source=i, evidence_excerpt="Result",
                           issue=f"Include publication year 2026 for [{i}] in the paragraph.")
              for i, sentence in enumerate(["Costs rose [1].", "Output fell [2]."], 1)]
    evidence = {1: {"year": "2026", "evidence_type": "peer_reviewed_article", "excerpt": "Costs rose."},
                2: {"year": "2026", "evidence_type": "coursework", "excerpt": "Output fell."}}
    revised = "Costs rose, according to a 2026 study [1]."
    def offline(model, prompt, payload, *, validate_repair):
        return validate_repair(json.dumps({"replacements": [revised, bad]}))
    monkeypatch.setattr(review, "_ask", offline)
    monkeypatch.setattr(review, "report_guardrail", lambda result, count: (True, result.raw))
    assert review._repair(original, claims, evidence) == revised + " Output fell [2]."


@pytest.mark.parametrize("term", ["surpassed", "exceeded", "over", "above", "more than"])
def test_lower_bounds(term):
    evidence = {1: {"excerpt": "The capacity was over 2.8 GW."}}
    assert not any(f["check_type"] == "dropped_bound" for f in quantity_flags(
        f"Capacity {term} 2.8 GW [1].", evidence))
    assert any(f["check_type"] == "dropped_bound" for f in quantity_flags("Capacity was 2.8 GW [1].", evidence))


def test_html_cells_and_header_survive_extraction():
    html = ("<table><tr><th>Crop</th><th>Acres in Utah</th><th>Shade</th></tr>"
            "<tr><td>Wheat</td><td>87,000</td><td><b>30%</b></td></tr></table>")
    expected = "Crop | Acres in Utah | Shade\nWheat | 87,000 | 30%"
    assert search.extract_key_sentences(html, "wheat") == expected
    assert expected in search.grounded_excerpt(html, "", "2026")
    assert expected in search._page_metadata(("<section class='abstract'>" + html + "</section>").encode())["abstract"]


@pytest.mark.parametrize("claim", ["The analysis used N=490,000 baseline plant count equivalent [1].",
                                  "| Alfalfa | 6% | N = 490,000 equivalent | [1] |"])
def test_acres_do_not_support_sample_size(claim):
    def issues(text):
        return [f for f in quantity_flags(claim, {1: {"excerpt": text}}) if f["check_type"] == "unsupported_sample_size"]
    assert issues("490,000 acres. 6% gain.")
    assert issues("Acres | Shade\n490,000 | 30%\nN=25 plots.")
    assert not issues("N = 490000. 6% gain.")
    assert not issues("The survey enrolled 490,000 households.")


@pytest.mark.parametrize("path", ["/courses/2022/ph240/mishra2", "/~student/notes", "/students/name"])
def test_coursework(path):
    url = "https://large.stanford.edu" + path
    assert search.authority_rank(url) == 3
    assert evidence_type({"url": url}) == "coursework"


def test_extension_summary():
    url = "https://extension.usu.edu/climate/research/agrivoltaics"
    assert evidence_type({"url": url}) == "extension_summary"
    assert search.authority_rank(url) == 2
    assert search.authority_rank("https://research.usu.edu/papers/primary.pdf") == 1


def test_pdf_affiliation_and_arxiv_export():
    names = "Habeel Alam and Nauman Zafar Butt"
    department = "Department of Electrical Engineering"
    meta = search.pdf_heading_metadata(["A new model for solar module tracking", names, department, "Abstract"])
    assert meta["institution"] == department
    row = {"url": "https://arxiv.org/pdf/2310.16946", "title": "Solar module tracking in agriculture",
           "author": names, "year": "2023", "institution": names + " " + department}
    assert "institution =" not in bibtex_entry(row)
    assert "institution =" not in bibtex_entry(dict(row, institution=department))
    assert "institution = {Lahore University of Management Sciences}" in bibtex_entry(
        dict(row, institution="Lahore University of Management Sciences"))


@pytest.mark.parametrize("failure", [503, "timeout"])
def test_ieee_crossref_recovery(monkeypatch, failure):
    record = {"title": [TITLE], "DOI": "10.1109/JPHOTOV.2022.3215087", "type": "journal-article",
              "published": {"date-parts": [[2023, 1]]}, "container-title": ["IEEE Journal of Photovoltaics"],
              "author": [{"family": "Alam", "given": "Habeel"}, {"family": "Alam", "given": "Muhammad Ashraful"},
                         {"family": "Butt", "given": "Nauman Zafar"}]}
    session = Mock()
    first = mock_session({}, 503).request.return_value
    if failure == "timeout":
        first.__aenter__.side_effect = asyncio.TimeoutError()
    session.request.side_effect = [first, mock_session({"message": {"items": [record]}}).request.return_value]
    monkeypatch.setenv("CROSSREF_MAILTO", "research@example.org")
    result = asyncio.run(LOOKUP(session, TITLE))
    assert session.request.call_count == 2
    assert "research@example.org" in session.request.call_args.kwargs["headers"]["User-Agent"]
    assert publication_year(result) == "2023" and result["doi"] == record["DOI"]
    assert "Butt" in result["author"] and result["journal"] == "IEEE Journal of Photovoltaics"


def test_registry_failure_audited(monkeypatch):
    async def probe(*args):
        return "bot_blocked", {}
    monkeypatch.setattr(search, "_probe", probe)
    audit = {}
    row, = asyncio.run(search.check_candidates([dict(url=IEEE, title=TITLE, snippet="Field data")], audit))
    assert audit["crossref_title_failures"] == 1
    assert row["metadata_diagnostics"]["crossref_title"] == "unavailable_or_unmatched"
    assert row["citation_metadata"] == {}


def test_comparison_scope():
    for prompt in (METHODOLOGY_RULES, review.REVIEW_PROMPT):
        assert "two rows per pillar" in prompt
        assert "population" in prompt
    assert "no significant difference" in METHODOLOGY_RULES


def test_partial_repair_reaches_recheck_offline(monkeypatch):
    first, second = "Prices rose [1].", "Output fell [2]."
    original = first + " " + second
    corrected = "Prices rose, according to a 2023 industry article [1]."
    sources = [{"url": "https://news.example/story", "snippet": "Prices rose.", "publication_year": "2023"},
               {"url": "https://large.stanford.edu/courses/2022/ph240/mishra2", "snippet": "Output fell."}]

    def flags(body, evidence):
        return [dict(sentence=sentence, cited_source=i, evidence_excerpt=evidence[i]["excerpt"],
                     issue=f"Include publication year 2023 for [{i}] in the paragraph.")
                for i, sentence in enumerate((first, second), 1) if sentence in body]

    stages = []

    def offline(model, prompt, payload, **kwargs):
        stages.append(review._request.get()["stage"])
        if prompt == review.REPAIR_PROMPT:
            edits = [corrected if edit["sentence"] == first else "A 2026 study found lower output [2]."
                     for edit in payload["edits"]]
            return kwargs["validate_repair"](json.dumps({"replacements": edits}))
        return review.Review(score=10, material_errors=[])

    monkeypatch.setattr(review, "_ask", offline)
    monkeypatch.setattr(review, "local_flags", flags)
    monkeypatch.setattr(review, "quantity_flags", lambda *args: [])
    monkeypatch.setattr(review, "report_guardrail", lambda result, count: (True, result.raw))
    retained, result = review.verify_and_repair(original, sources)
    assert stages == ["review", "repair", "recheck"]
    assert retained == corrected + " " + second
    assert [flag["cited_source"] for flag in result["flagged_claims"]] == [2]
