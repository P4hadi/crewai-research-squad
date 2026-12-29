"""Offline regressions for publication identity, evidence and body numbering."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tools import search_tools as search
from backend.tools.publications import curate


def paper(url, title, snippet=""):
    return {"url": url, "title": title, "snippet": snippet}


@pytest.mark.parametrize("identifier,mirror", [
    ("doi: 10.4103/picr.picr_143_24.", "https://doi.org/10.4103/PICR.PICR_143_24"),
    ("PMID: 12345678", "https://pubmed.ncbi.nlm.nih.gov/12345678/"),
    ("PMCID: PMC12288944", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12288944/"),
])
def test_publication_identity_and_backfill(identifier, mirror):
    copies = [
        paper("https://press.example/paper", "Results from a national registry", identifier),
        paper(mirror, "Research trends in health artificial intelligence in India"),
        paper("https://press.example/other", "Technical infrastructure for healthcare systems"),
    ]
    assert [s["url"] for s in curate(copies, 2)] == [mirror, copies[-1]["url"]]


def test_pmc_and_publisher_dedup_before_approval(monkeypatch):
    title = "Exploring Indian research trends in artificial intelligence for human health"
    pmc = "https://pmc.ncbi.nlm.nih.gov/articles/PMC12288944/"
    publisher = "https://journals.lww.com/picr/article"
    meta = {
        publisher: {"title": title + "...", "snippet": "DOI: 10.4103/picr.picr_143_24"},
        pmc: {"title": title + ": An analysis of the WHO trial registry data",
              "snippet": "doi:10.4103/picr.picr_143_24"},
    }
    monkeypatch.setattr(main, "search_pool", lambda: meta)
    rows = main.parse_dossier_to_sources(21, f"### Article 1: {publisher}\n### Article 2: {pmc}")
    assert len(rows) == 1 and rows[0].url == pmc
    assert rows[0].title == meta[pmc]["title"]
    # Title alone also identifies the mirror if the DOI was lost.
    candidates = [paper(publisher, title + " in 2024"), paper(pmc, title + " in India")]
    assert [s["url"] for s in curate(candidates, 10)] == [pmc]


@pytest.mark.parametrize("label", ["ISSN: 2640-4133", "Original research", "Press Release",
                                    "Volume 16 | Special Issue 06", "Exploring research trends..."])
def test_recover_heading(label):
    snippet = "ISSN: 2640-4133\nPage 17 of 24\n# Clinical accuracy in primary care\nMethods follow."
    assert main._clean_title(label, "https://example.org/article", snippet) == "Clinical accuracy in primary care"
    assert main._clean_title(label, "https://example.org/clinical-accuracy-119564.pdf") == "Clinical Accuracy"


def test_results_survive_snippet_budget():
    text = ("Adv Bioeng Biomed Sci Res\nISSN: 2640-4133\nPage 19 of 25\n"
            + "Screening in Punjab took place in February 2023. " * 35
            + "Results: sensitivity was 93.3%, but 38% of images were ungradable.")
    excerpt = search.extract_key_sentences(text, "Punjab screening February 2023", max_chars=95)
    assert "93.3%" in excerpt and "38%" in excerpt and len(excerpt) <= 95
    short = search.extract_key_sentences(text, "screening", max_chars=3000)
    assert all(noise not in short for noise in ("ISSN", "Adv Bioeng", "Page 19"))


def test_eight_of_ten_renumbered_with_grouped_and_repeated_ids():
    sources = [{"title": str(i)} for i in range(1, 11)]
    review = {"flagged_claims": [{"sentence": "Study [10, 3].", "cited_source": 3}]}
    text, used = main.compact_citations("Study [10, 3]. More [1], [2], [4, 6, 7, 9]. Again [10].", sources, review)
    assert text == "Study [1, 2]. More [3], [4], [5, 6, 7, 8]. Again [1]."
    assert [s["title"] for s in used] == ["10", "3", "1", "2", "4", "6", "7", "9"]
    assert [s["citation_num"] for s in used] == list(range(1, 9))
    assert review["flagged_claims"][0] == {"cited_source": 2, "sentence": "Study [1, 2]."}


@pytest.mark.parametrize("sentence,excerpt,expected", [
    ("143 out of 202 stated as 73.76% [1].", "Study results", "70.79%"),
    ("143 (73.76%) [1].", "A total of 202 trials were analyzed.", "70.79%"),
    ("Of 143 studies, 73 (36.14%) were surveys [1].", "202 studies were analyzed.", "51.05%"),
    ("India has 30% of the workforce in rural areas [1].", "Survey", "year"),
    ("Indian hospitals must comply with HIPAA and GDPR [1].", "Privacy", "regulation"),
    ("Screening reduces travel and waiting times [1].", "Accuracy was 85%.", "endpoint"),
])
def test_local_warnings_reach_the_single_repair_even_after_a_clean_score(monkeypatch, sentence, excerpt, expected):
    ask = Mock(return_value='{"score":9.5,"material_errors":[]}')
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setattr(verifier, "_complete", ask)
    _, result = verifier.verify_and_repair(sentence, [{"url": "https://example.edu", "snippet": excerpt}])
    assert ask.call_count == 2
    assert "checks" in ask.call_args_list[0].args[2]
    assert expected in ask.call_args_list[1].args[2]["edits"][0]["issue"]
    assert result["status"] == "needs_review"
    assert expected in result["flagged_claims"][0]["issue"]


def test_qualified_claims_do_not_raise_scope_warnings():
    report = ("Of 202 studies, 143 (70.79%) were observational [1]. "
              "In 2011, 70% of the population lived in rural India [1]. "
              "GDPR territorial scope depends on cross-border processing [1].")
    assert verifier.local_flags(report, {1: {"excerpt": "Accuracy was 88%."}}) == []


def test_writer_exports_only_cited_approvals(monkeypatch, tmp_path):
    session = SimpleNamespace(status="writing")
    db = AsyncMock()
    db.get.return_value = session
    db.execute.return_value = Mock()
    db.execute.return_value.scalars.return_value.first.return_value = None
    context = AsyncMock()
    context.__aenter__.return_value = db
    monkeypatch.setattr(main, "AsyncSessionLocal", lambda: context)
    monkeypatch.setattr(main, "__file__", str(tmp_path / "backend" / "main.py"))
    (tmp_path / "output").mkdir()
    body = "# Findings\\n\\n## Abstract\\n\\nFirst [10, 3]. Others [1], [2], [4, 6, 7, 9]."
    writer = Mock()
    writer.run_writing_phase.return_value = body
    monkeypatch.setattr(main, "HierarchicalResearchCrew", lambda _: writer)
    monkeypatch.setattr(main, "with_model_fallback", lambda role, model, call, retry: call(model))
    monkeypatch.setattr(main, "verify_and_repair", lambda text, sources: (text, {}))
    sources = [paper(f"https://example.edu/paper/{n}", f"Clinical evidence {n}", "Study data")
               for n in range(1, 11)]
    asyncio.run(main.run_writing_phase_task(21, "Study", sources))
    assert session.status == "completed"
    assert session.claim_verification["diagnostics"] == {
        "failed_attempts": [], "git_commit": main.BUILD_COMMIT, "review_status": "review_unavailable",
        "source_tier_counts": {"tier_1": 8, "tier_2": 0, "tier_3": 0},
    }
    text, refs = session.final_report.split("## References")
    assert "First [1, 2]. Others [3], [4], [5, 6, 7, 8]." in text
    bib = (tmp_path / "output/session_21.bib").read_text(encoding="utf8")
    assert len(refs.strip().splitlines()) == bib.count("@misc") == 8
    for n, old in enumerate([10, 3, 1, 2, 4, 6, 7, 9], 1):
        assert f"{n}. [Clinical evidence {old}](https://example.edu/paper/{old})" in refs
        assert f"https://example.edu/paper/{old}" in bib


def test_source_range_prioritizes_quality_without_filling_spare_slots():
    titles = ["Photosynthesis", "Bridge safety", "Rural literacy", "Tax policy",
              "Ocean currents", "Supply networks", "Power grids", "Child health",
              "Housing supply", "Battery storage", "Air pollution"]
    primary = [paper(f"https://institute{i}.edu/paper", title) for i, title in enumerate(titles)]
    extras = [paper(f"https://news{i}.org/story", title) for i, title in enumerate(titles[5:])]
    blocked = [paper(f"https://www.{host}/story", host)
               for host in ["scribehow.com", "wifitalents.com", "absorb.md", "wikipedia.org"]]
    assert not curate(blocked, 10)
    assert len(curate(primary[:3], 10)) == 3
    assert len(curate(primary[:4] + extras, 10)) == 5
    assert len(curate(primary[:5] + extras + blocked, 10)) == 5
    assert len(curate(primary[:7], 10)) == 7
    assert len(curate(primary, 15)) == 10
