"""Session-independent Phase 3.2 regression fixtures. All provider/fetch calls mocked."""
import asyncio
import json
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks.quantity_checks import quantity_flags
from backend.tools import search_tools as search
from backend.tools.bibliography import crossref_metadata, publication_year, source_doi
from backend.tools.sentences import split_sentences


@pytest.mark.parametrize("level", ["90% CI", "95% CI", "95%CI", "99% CI"])
def test_ci_level_is_not_an_outcome_share(level):
    sentence = f"Sensitivity was 0.67 ({level} 0.58-0.74) [1]."
    evidence = {1: {"excerpt": f"Sensitivity was 0.67 ({level} 0.58-0.74). N=73 patients."}}
    assert verifier._arithmetic_issues(sentence, evidence[1]["excerpt"], 73) == []
    assert not quantity_flags(sentence, evidence)
    # CI immunity must not disable genuine inconsistent count/share arithmetic.
    assert verifier._arithmetic_issues("143 of 202 patients (73.76%)", "", None)


@pytest.mark.parametrize("abbreviation", ["vs.", "et al.", "e.g.", "i.e.", "Fig.", "No.", "Dr.", "s."])
def test_abbreviation_boundaries(abbreviation):
    sentence = f"Investigators {abbreviation} Smith reported 89.8% [3584/3990], P = 0.730) [2]."
    assert split_sentences(sentence + " A separate claim [1].") == [
        sentence, "A separate claim [1]."]


def test_local_and_quantity_findings_keep_parent_sentence():
    sentence = "Accuracy vs. sensitivity was 89.8% [3584/3990], P = 0.730) [2]."
    evidence = {2: {"excerpt": "Sensitivity was 87%. N=3990 patients."}}
    flags = verifier.local_flags(sentence, evidence) + quantity_flags(sentence, evidence)
    assert flags and all(flag["sentence"] == sentence for flag in flags)


@pytest.mark.parametrize("fraction", ["[3574/3990]", "[12/73]"])
def test_fraction_not_altered_citation(monkeypatch, fraction):
    original = f"Sensitivity was measured {fraction} [1, 2]."
    replacement = f"Sensitivity was reported {fraction} [1, 2]."
    claim = verifier.Claim(sentence=original, cited_source=1, evidence_excerpt="Evidence", issue="Wording")
    monkeypatch.setattr(verifier, "report_guardrail", lambda output, count: (True, output.raw))
    assert verifier._apply_repair(original, [claim], 2, [replacement]) == replacement
    with pytest.raises(verifier.RepairValidationError, match="invalid_value"):
        verifier._apply_repair(original, [claim], 2, [replacement.replace("[1, 2]", "[1, 3]")])


def test_overlapping_repair_targets_merge_and_deduplicate(monkeypatch):
    text = "Accuracy vs. sensitivity was 89.8% [3584/3990], P = 0.730) [2]."
    shorter = "89.8% [3584/3990], P = 0.730) [2]"
    findings = [
        dict(sentence=span, cited_source=2, evidence_excerpt="Evidence", issue=issue)
        for span, issue in [(text, "Check denominator"), (shorter, "Check denominator"),
                            (shorter, "Preserve significance")]
    ]
    targets = verifier._repair_targets(findings, text)
    assert len(targets) == 1 and targets[0].sentence == text
    assert targets[0].issue == "Check denominator Preserve significance"
    seen = []
    def ask(model, prompt, payload, *, validate_repair):
        seen.append(payload)
        return validate_repair(json.dumps({"replacements": [text]}))
    monkeypatch.setattr(verifier, "_ask", ask)
    monkeypatch.setattr(verifier, "report_guardrail", lambda output, count: (True, output.raw))
    assert verifier._repair(text, targets, {2: {"excerpt": "Evidence"}, 1: {"excerpt": "Other"}}) == text
    assert len(seen[0]["edits"]) == 1


def test_partial_overlap_becomes_single_span():
    body = "Left sentence fragment and overlapping right fragment [1]."
    first = body[:body.index("right")]
    second = body[body.index("and"):]
    findings = [dict(sentence=s, cited_source=1, evidence_excerpt="Evidence", issue=s)
                for s in (first, second)]
    target, = verifier._repair_targets(findings, body)
    assert target.sentence == body


def test_compaction_remaps_issue_but_not_evidence_fraction():
    sentence = "Result [4]. Another [2]."
    findings = {"flagged_claims": [{"sentence": "Result [4].", "cited_source": 4,
        "evidence_excerpt": "Source measurement [12/73]", "issue": "Check source [4] against reference [2]."}]}
    sources = [{"url": f"https://example.edu/{i}", "title": str(i)} for i in range(4)]
    result, used = main.compact_citations(sentence, sources, findings)
    claim = findings["flagged_claims"][0]
    assert result == "Result [1]. Another [2]." and len(used) == 2
    assert claim["issue"] == "Check source [1] against reference [2]."
    assert claim["evidence_excerpt"] == "Source measurement [12/73]"
    assert claim["sentence"] == "Result [1]." and claim["cited_source"] == 1


def test_client_challenge_classification_and_title():
    assert search._page_metadata(b"<html><title>Client Challenge</title><body>Please wait</body></html>") == {"_status": "bot_blocked"}
    assert search.interstitial_status("cLiEnT ChAlLeNgE") == "bot_blocked"
    assert search.clean_title("Client Challenge", "", "") == ""
    assert search.clean_title("Client Challenge - Publisher Request", "", "") == ""
    assert search.clean_title("Client Challenge", "https://example.edu/medical-study", "# Medical Imaging Study") == "Medical Imaging Study"


@pytest.mark.parametrize("article", ["s41746-021-00438-z", "s41591-024-12345-6",
                                    "s41586-023-45678-z", "s41598-022-00438-x"])
def test_nature_standard_doi(article):
    assert source_doi({"url": "https://nature.com/articles/" + article}) == "10.1038/" + article


def test_challenged_nature_enriches_crossref(monkeypatch):
    doi = "10.1038/s41746-021-00438-z"
    url = "https://nature.com/articles/s41746-021-00438-z"
    async def probe(*args):
        return "bot_blocked", {}
    lookup = Mock()
    async def registry(session, actual_doi, arxiv):
        lookup(actual_doi, arxiv)
        return crossref_metadata({"message": {
            "DOI": doi, "title": ["Evaluating Imaging Models in Clinical Practice"],
            "type": "journal-article", "container-title": ["npj Digital Medicine"],
            "author": [{"given": "Alice", "family": "Example"}],
            "published": {"date-parts": [[2021, 5, 1]]},
            "abstract": "Methods: N=73 patients. Results: Sensitivity was 0.67."
        }}, doi)
    monkeypatch.setattr(search, "_probe", probe)
    monkeypatch.setattr(search, "_lookup", registry)
    row, = asyncio.run(search.check_candidates([{"url": url, "title": "Client Challenge", "snippet": "Search evidence."}]))
    lookup.assert_called_once_with(doi, None)
    assert row["link_status"] == "bot_blocked"
    assert row["title"] == "Evaluating Imaging Models in Clinical Practice"
    metadata = row["citation_metadata"]
    assert metadata["doi"] == doi and metadata["author"] == "Alice Example"
    assert metadata["journal"] == "npj Digital Medicine" and publication_year(metadata) == "2021"
    assert row["snippet"].startswith("[Primary Abstract | Year: 2021]")
    assert "Client Challenge" not in main.bibtex_entry(row)


@pytest.mark.parametrize("filename", ["ai-deployment-fundamentals-for-medical-imaging-2024.pdf",
                                      "medical_imaging_2024.pdf"])
def test_pdf_filename_year(filename):
    assert publication_year({"url": "https://agency.gov/2026/04/" + filename}) == "2024"
    assert publication_year({"url": "https://agency.gov/2026/04/imaging.pdf"}) is None


def test_structured_abstract_keeps_numeric_methods_results():
    abstract = "Background: " + "Imaging systems have broad potential. " * 75
    methods = "Methods: N=3990 patients were evaluated with 73 radiologists."
    results = "Results: Sensitivity was 0.67 (95%CI 0.58-0.74), specificity 89.8% [3584/3990], P = 0.730."
    abstract += methods + " " + results + " Additional background detail. " * 65
    abstract += "Conclusions: Clinical benefit was not established. " + "General discussion. " * 20
    excerpt = search.grounded_excerpt(abstract, "", "2024")
    assert len(excerpt) <= 1700 and search.WRITER_SNIPPET_CHARS == 1700
    assert methods in excerpt and results in excerpt
    assert "Clinical benefit was not established." in excerpt
    # An outcome-rich sentence must survive the old cap too, by selection rather than a cut.
    selected = search._trim_primary_abstract(abstract, 650)
    assert "N=3990" in selected and "89.8% [3584/3990], P = 0.730." in selected


def test_reference_tail_stripping():
    text = "Results: Accuracy was 89%.\nReferences\n[1] Other paper.\n[2] Another paper."
    assert search.clean_snippet(text) == "Results: Accuracy was 89%."
    assert search.clean_snippet("Results: Accuracy was 89%.\n1. Doe et al. 2023. Journal.\n2. Roe 2024.") == "Results: Accuracy was 89%."
    assert "[12/73]" in search.clean_snippet("Sensitivity [12/73] was measured.")
    result_list = "1. Accuracy was 89% in 2023.\n2. Specificity was 91% in 2024."
    assert search.clean_snippet(result_list) == result_list


@pytest.mark.parametrize("negative", ["not statistically significant", "no significant difference", "non-significant"])
def test_significance_contradiction(negative):
    sentence = "The model significantly enhanced sensitivity to 0.67 [1]."
    flags = quantity_flags(sentence, {1: {"excerpt": f"Sensitivity was 0.67; the result was {negative}."}})
    assert any(flag["check_type"] == "significance_overclaim" for flag in flags)


@pytest.mark.parametrize("sentence,excerpt", [
    ("Sensitivity significantly increased to 0.67 [1].", "Sensitivity increased to 0.67, a statistically significant result."),
    ("The difference was not statistically significant [1].", "No significant difference."),
    ("Sensitivity was 0.67 [1].", "Sensitivity was 0.67, not statistically significant."),
])
def test_significance_controls(sentence, excerpt):
    assert not any(flag["check_type"] == "significance_overclaim"
                   for flag in quantity_flags(sentence, {1: {"excerpt": excerpt}}))


def test_statistical_prompt_rules(monkeypatch):
    from backend.tasks import crew_tasks
    factory = object.__new__(crew_tasks.ResearchCrewTasks)
    factory.report_config = {"report_writing_task": {"description": "Write a paper.", "expected_output": "Markdown"}}
    monkeypatch.setattr(crew_tasks, "Task", lambda **kwargs: kwargs)
    writer = factory.report_writing_task(None, "unused.md")["description"]
    for rule in ["multi-tier", "prevalence", "recommends"]:
        assert rule in verifier.REVIEW_PROMPT and rule in writer
    assert "non-significance" in verifier.REVIEW_PROMPT
    assert "non-significant difference" in writer
