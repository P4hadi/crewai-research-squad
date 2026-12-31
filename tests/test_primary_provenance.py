"""Structural regressions; provider, retrieval and registry calls are mocked."""
import asyncio
import json
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import evidence_type, publication_year, crossref_title_metadata
from backend.tools.publications import curate
from test_phase34 import mock_session

TITLE_LOOKUP = search._lookup_title
TITLE = "Systematic comparison of solid-state batteries and lithium-ion batteries"
URL = "https://ieeexplore.ieee.org/document/10853363"
BANNER = "Fa R A Day I N S I G H T S - I S S U E 5: F E B R U A Ry 2020"


def sources(count):
    names = ["Cement chemistry", "Steel furnace trials", "Refinery economics", "Grid storage policy"]
    return [{"url": f"https://institute{i}.edu/paper", "title": names[i],
             "snippet": "Measured capture rate was 90%.", "link_status": "ok"} for i in range(count)]


@pytest.mark.parametrize("strong_count", [0, 1, 2, 3])
def test_hard_secondary_cap_also_applies_to_shortfalls(strong_count):
    weak = [{"url": f"https://news{i}.example/item", "title": title, "link_status": "ok"}
            for i, title in enumerate(["Supply networks", "Mineral extraction", "Employment trends", "Trade logistics"])]
    selected = curate(sources(strong_count) + weak, 10)
    assert sum(search.authority_rank(row["url"], row["title"]) == 3 for row in selected) <= 1
    assert len(selected) == strong_count + 1


@pytest.mark.parametrize("host", ["dataintelo.com", "grandviewresearch.com", "mordorintelligence.com",
                                  "fortunebusinessinsights.com", "precedenceresearch.com", "intelligentliving.co"])
def test_marketing_and_lifestyle_domains_excluded(host):
    assert not curate([{"url": "https://www." + host + "/paper", "title": "Battery comparison"}], 10)
    assert search.blocked_url("https://blog." + host + "/page")


def test_market_title_and_tier_three_pillar_are_not_primary_evidence():
    assert not curate([{"url": "https://news.example/item", "title": "Battery Market Size, Share & Forecast Report"}], 10)
    blog = {"url": "https://secondary.example/item", "title": "Battery comparison",
            "snippet": "Energy density was 600 Wh/kg. Cycle life was 1500 cycles."}
    assert not main._pillar_supported("energy density", [blog], "Battery energy density")


def test_four_strong_sources_after_backfill_are_not_padded(monkeypatch):
    async def probe(*args):
        return "ok", {}
    monkeypatch.setattr(search, "_probe", probe)
    backfill = Mock(return_value=[])
    monkeypatch.setattr(main, "search_tavily_results", backfill)
    rows = sources(4) + [{"url": "https://news.example/post", "title": "Finance outlook"}]
    checked = asyncio.run(main._check_with_backfill("Industrial research", rows, {}))
    assert len(curate(checked, 10, "Industrial research")) == 4
    assert all(search.authority_rank(row["url"], row.get("title")) <= 2 for row in checked)
    backfill.assert_called_once()
    assert {"arxiv.org", "pubmed.ncbi.nlm.nih.gov", "doi.org", "nrel.gov", "oecd.org", "mit.edu", "cam.ac.uk"} <= set(backfill.call_args.kwargs["include_domains"])


def test_download_boilerplate_is_never_a_primary_abstract():
    excerpt = search.grounded_excerpt("Download Reference Data on IJERT | Published by Alex",
                                      "Results: Retention was 90%.", "2025")
    assert "[Primary Abstract" not in excerpt and "Retention was 90%" in excerpt
    assert search.grounded_excerpt("We measured 90% retention.", "", "2025").startswith("[Primary Abstract")


@pytest.mark.parametrize("source,expected", [
    ({"url": "https://arxiv.org/abs/2402.08430"}, "preprint"),
    ({"url": "https://agency.gov/report.pdf"}, "institutional_report"),
    ({"url": URL, "title": TITLE}, "peer_reviewed_article"),
    ({"url": "https://news.example/item"}, "industry_article"),
    ({"url": "https://dataintelo.com/report"}, "market_report"),
    ({"url": "https://agency.gov/presentation.pdf"}, "presentation"),
])
def test_explicit_evidence_classification(source, expected):
    assert evidence_type(source) == expected


def test_writer_review_and_repair_receive_identity_without_changing_budgets(monkeypatch):
    source = {"citation_num": 1, "title": "Battery comparison", "url": "https://news.example/item",
              "publication_year": "2026", "snippet": "Targets remain under review."}
    writer = main.writer_evidence([source], "gemini/test")
    assert all(value in writer for value in ("Battery comparison", "industry_article", "2026", "Tier 3"))
    row = {"title": source["title"], "year": "2026", "evidence_type": "industry_article", "excerpt": source["snippet"]}
    evidence = {1: row}
    original = "Targets remain under review [1]."
    claim = verifier.Claim(sentence=original, cited_source=1, evidence_excerpt=row["excerpt"], issue="Include year")
    payload = verifier._review_payload(original, evidence, [])
    assert payload["sources"][1]["title"] == row["title"]
    assert payload["sources"][1]["evidence_type"] == "industry_article"
    selected, repair = verifier._repair_payload(original, [claim], evidence)
    assert repair["sources"][1] == row
    assert len(verifier.REVIEW_PROMPT) + len(json.dumps(payload, ensure_ascii=False)) <= 18000
    assert len(verifier.REPAIR_PROMPT) + len(json.dumps(repair, ensure_ascii=False)) <= 20000
    monkeypatch.setattr(verifier, "report_guardrail", lambda result, count: (True, result.raw))
    def ask(model, prompt, request, *, validate_repair):
        assert request["sources"][1]["evidence_type"] == "industry_article"
        with pytest.raises(verifier.RepairValidationError) as caught:
            validate_repair('{"replacements":["A 2026 study reports targets [1]."]}')
        assert caught.value.reason == "misclassified_evidence"
        with pytest.raises(verifier.RepairValidationError) as caught:
            validate_repair('{"replacements":["Targets remain under review, according to a 2026 industry article [1]."]}')
        assert caught.value.reason == "appended_attribution"
        return validate_repair('{"replacements":["The 2026 industry article reports targets [1]."]}')
    monkeypatch.setattr(verifier, "_ask", ask)
    assert verifier._repair(original, [claim], evidence) == "The 2026 industry article reports targets [1]."


@pytest.mark.parametrize("verb", ["achieves", "delivers", "supports"])
def test_target_figures_are_not_achieved_results(verb):
    evidence = {1: {"excerpt": "Near-Term Target: 400-600 Wh/kg."}}
    findings = quantity_flags(f"The technology {verb} 400-600 Wh/kg [1].", evidence)
    assert any(flag["check_type"] == "status" for flag in findings)
    assert not any(flag["check_type"] == "status" for flag in quantity_flags("The target is 400-600 Wh/kg [1].", evidence))


def test_target_table_header_does_not_relabel_control_values():
    excerpt = "Metric | Control | Solid-state (Near-Term Target)\nEnergy density | 250-300 Wh/kg | 400-600 Wh/kg"
    evidence = {1: {"excerpt": excerpt}}
    assert any(f["check_type"] == "status" for f in quantity_flags("Solid-state achieves 400-600 Wh/kg [1].", evidence))
    assert not any(f["check_type"] == "status" for f in quantity_flags("Control achieves 250-300 Wh/kg [1].", evidence))


def test_ratios_and_ceiling_conflicts_are_document_wide():
    evidence = {1: {"excerpt": "700-800 Wh/L and 300 Wh/kg."}, 2: {"excerpt": "900 Wh/L; theoretical ceiling 270 Wh/kg."}}
    report = ("Conventional cells have a baseline of 700-800 Wh/L [1].\n"
              "The prototype reaches 900 Wh/L, roughly double the baseline [2].\n"
              "Current lithium-ion cells reach 300 Wh/kg [1].\n"
              "The theoretical ceiling for lithium-ion is 270 Wh/kg [2].")
    flags = quantity_flags(report, evidence)
    assert {f["check_type"] for f in flags} >= {"document_ratio", "document_ceiling"}
    assert not any(f["check_type"] == "document_ratio" for f in quantity_flags(report.replace("900 Wh/L", "1500 Wh/L"), evidence))


def test_explicit_local_ratio_baseline_overrides_other_report_baselines():
    report = "The control baseline is 700-800 Wh/L [1].\nThe prototype reaches 900 Wh/L, double the old baseline of 450 Wh/L [1]."
    assert not any(f["check_type"] == "document_ratio" for f in quantity_flags(report, {1: {"excerpt": "450, 700-800 and 900 Wh/L."}}))


@pytest.mark.parametrize("url", [URL, "https://onlinelibrary.wiley.com/doi/unknown", "https://iopscience.iop.org/article/unknown"])
def test_general_publisher_title_lookup_uses_strict_crossref_match(monkeypatch, url):
    record = {"title": [TITLE], "DOI": "10.1049/icp.2024.3998", "type": "journal-article",
              "author": [{"given": "Yihe", "family": "Liu"}], "published": {"date-parts": [[2025, 1]]},
              "container-title": ["IET Conference Proceedings"]}
    data = {"message": {"items": [record]}}
    async def probe(*args):
        return "bot_blocked", {}
    async def lookup(session, title):
        return await TITLE_LOOKUP(mock_session(data), title)
    monkeypatch.setattr(search, "_probe", probe)
    registry = Mock(side_effect=lookup)
    monkeypatch.setattr(search, "_lookup_title", registry)
    row, = asyncio.run(search.check_candidates([{"url": url, "title": TITLE, "snippet": "Energy density comparison."}]))
    metadata = row["citation_metadata"]
    assert row["link_status"] == "bot_blocked" and publication_year(metadata) == "2025"
    assert metadata["author"] == "Yihe Liu" and metadata["doi"] == record["DOI"]
    assert metadata["journal"] == "IET Conference Proceedings"
    registry.assert_called_once()
    record["title"] = ["Unrelated industrial experiment on steel chemistry"]
    assert crossref_title_metadata(data, TITLE) == {}


def test_mixed_banner_recovers_true_heading_and_explicit_issue_year():
    title = "Solid-State Batteries: The Technology of the 2030s"
    subtitle = "but the Research Challenge of the 2020s"
    assert search.clean_title(BANNER, "") == ""
    lines = [BANNER, "Introduction", "Solid electrolytes are under development.", title, subtitle]
    metadata = search.pdf_heading_metadata(lines, [14, 12, 10, 24, 24])
    assert metadata["title"] == title + " " + subtitle
    assert publication_year(metadata) == "2020"
    assert metadata["year_provenance"] == "explicit_document_date"
    assert search.clean_title("A Study of AI in EV Cells and Safety", "")
