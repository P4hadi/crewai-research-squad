"""Offline regressions for preflight diagnostics and study provenance."""
import asyncio
import json
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks.crew_tasks import METHODOLOGY_RULES
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import bibtex_entry, evidence_type
from backend.tools.publications import curate


@pytest.mark.parametrize("oversize", [False, True])
def test_recheck_preflight_tracks_revised_payload(monkeypatch, oversize):
    original = "Approximately 50 million workers work remotely [1]."
    sources = [{"url": f"https://site{i}.edu/path", "title": "Heating outcomes " * 15,
                "snippet": "Results show 50 million workers. " * 40} for i in range(6)]
    revised = "Measured electricity demand [1]. " * (650 if oversize else 425)
    monkeypatch.setattr(verifier, "local_flags", lambda *args: [])
    monkeypatch.setattr(verifier, "quantity_flags", lambda body, data: [] if body != original else [
        dict(sentence=original, cited_source=1, evidence_excerpt="50 million workers", issue="Check scope")])
    def ask(model, prompt, payload, **kwargs):
        size = len(prompt) + len(json.dumps(payload, ensure_ascii=False))
        verifier._request.get().update(model="mock/test", request_chars=size)
        if prompt == verifier.REPAIR_PROMPT:
            return revised
        assert size <= 18000
        if payload["report"] == revised:
            assert len(payload["sources"]) == 6
            assert all(row["excerpt"] for row in payload["sources"].values())
        return verifier.Review(score=10, material_errors=[])
    mock = Mock(side_effect=ask)
    monkeypatch.setattr(verifier, "_ask", mock)
    body, result = verifier.verify_and_repair(original, sources)
    diag = result["diagnostics"]
    assert diag["stage"] == "recheck"
    if oversize:
        failure, = diag["failed_attempts"]
        assert failure["stage"] == "recheck" and failure["model"] is None
        assert failure["error_subtype"] == "request_size_exceeded"
        assert failure["request_chars"] == diag["request_chars"] > 18000
        assert "Measured electricity" not in json.dumps(diag)
        assert body == original and mock.call_count == 2
    else:
        assert mock.call_count == 3 and body == revised and not diag["failed_attempts"]


@pytest.mark.parametrize("duration", ["years", "year", "months", "weeks", "days", "decades"])
def test_time_window_is_not_a_bound(duration):
    flags = quantity_flags(f"Costs fell 11% in 10 {duration} [1].",
                           {1: {"excerpt": f"Costs fell 11% over 10 {duration}."}})
    assert not any(f["check_type"] == "dropped_bound" for f in flags)
    assert any(f["check_type"] == "dropped_bound" for f in quantity_flags(
        "There were 10 homes [1].", {1: {"excerpt": "There were over 10 homes."}}))


def test_free_text_citation_ids_follow_export():
    finding = dict(sentence="Test [4].", cited_source=4, issue="Citation [4] and citation [2] conflict.")
    main.compact_citations("Test [4]. Other [2].", [{} for _ in range(4)], {"flagged_claims": [finding]})
    assert finding["issue"] == "Citation [1] and citation [2] conflict."


@pytest.mark.parametrize("url", ["https://oerc.ox.ac.uk/news/heat", "https://www.mit.edu/news/example"])
def test_university_provenance(url):
    assert evidence_type({"url": url}) == "university_news"
    assert search.authority_rank(url) == 2


def test_hub_and_primary_report():
    hub = "https://www.energy.gov/eere/buildings/us-residential-building-stock-decarbonization-analysis"
    assert search.authority_rank(hub) == 2
    assert evidence_type({"url": hub}) == "institutional_portal"
    assert search.authority_rank("https://www.energy.gov/reports/field-study.pdf") == 1
    assert search.authority_rank("https://www.energy.gov/resources/individual-report") == 1
    for prompt in (METHODOLOGY_RULES, verifier.REVIEW_PROMPT):
        assert "sample" in prompt and "validation error" in prompt


def test_current_heating_evidence_preferred():
    old = {"url": "https://firedoc.nist.gov/article/123", "title": "Field Performance in the Cooling Mode",
           "citation_metadata": {"publication_year": "1985"}}
    modern = {"url": "https://www.research.edu/study", "title": "Household heating efficiency results",
              "publication_year": "2024"}
    assert curate([old, modern], 2, "Residential heating decarbonization")[0]["url"] == modern["url"]
    assert curate([old, modern], 2, "Historical cooling trends in 1985")[0]["url"] == old["url"]
    for row in (dict(old, title="Historic technical report"), dict(old, publication_year="2023", citation_metadata={})):
        assert curate([row, modern], 2, "Residential heating decarbonization")[0]["url"] == modern["url"]


@pytest.mark.parametrize("label", ["McBride Thesis - Master Draft", "Final Draft", "Draft - Thesis", "Untitled"])
def test_thesis_slug_replaces_placeholder(label):
    url = "https://energy.mit.edu/Clean-heat-at-what-cost-Economic-optimization-of-residential-space-heating-in-Massachusetts.pdf"
    assert search.clean_title(label, url).lower() == "clean heat at what cost economic optimization of residential space heating in massachusetts"


def test_fire_catalogue_to_export(monkeypatch):
    async def probe(*args):
        return "ok", {}
    monkeypatch.setattr(search, "_probe", probe)
    title = "Field Performance of Three Residential Heat Pumps in the Cooling Mode."
    snippet = ("Author Parken, W. H. | Didion, D. A. | Wojciechowski, P. H. | Chern, L. Title " + title
               + " Corporate National Bureau of Standards, Gaithersburg, MD Report NBSIR 85-3107\nMarch 1985")
    row, = asyncio.run(search.check_candidates([dict(url="https://firedoc.nist.gov/article/123",
        title=title + " \u00b7 FireDOC Search", snippet=snippet)]))
    assert row["title"] == title
    meta = row["citation_metadata"]
    assert meta["publication_year"] == "1985"
    assert meta["institution"] == "National Bureau of Standards"
    assert "Parken, W. H. and Didion" in meta["author"]
    bib = bibtex_entry(row)
    assert bib.startswith("@techreport") and "NBSIR 85-3107" in bib and "1985" in bib


@pytest.mark.parametrize("stage", ["review", "repair", "recheck"])
def test_preflight_exceptions_never_reuse_provider_context(monkeypatch, stage):
    def preflight(*args):
        raise ValueError("private provider and report information")

    def scored():
        verifier._request.get().update(model="mock/review", request_chars=17001)
        return verifier.Review(score=7, material_errors=[])

    def repair(*args):
        verifier._request.get().update(model="mock/repair", request_chars=10021)
        return "Corrected claim [1]."

    finding = dict(sentence="Original [1].", cited_source=1, evidence_excerpt="Private", issue="Review")
    monkeypatch.setattr(verifier, "local_flags", lambda *a: [finding])
    monkeypatch.setattr(verifier, "quantity_flags", lambda *a: [])

    def review(*args):
        if verifier._request.get()["stage"] == stage:
            preflight()
        return scored()

    monkeypatch.setattr(verifier, "_review", review)
    monkeypatch.setattr(verifier, "_repair", preflight if stage == "repair" else repair)
    _, result = verifier.verify_and_repair("Original [1].", [{"url": "https://test.edu/", "snippet": "Private"}])
    diag = result["diagnostics"]
    attempt, = diag["failed_attempts"]
    assert attempt["stage"] == stage and attempt["request_chars"] == 0
    assert attempt["error_subtype"] == "preflight_error"
    assert diag["model"] is None and diag["approx_input_tokens"] == 0
    assert "Private" not in json.dumps(diag)
