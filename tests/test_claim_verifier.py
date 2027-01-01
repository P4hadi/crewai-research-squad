import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend import main
from backend.tasks import claim_verifier as verifier
from backend.tasks.crew_tasks import REPORT_SECTIONS
from backend.tools import search_tools as search


@pytest.mark.parametrize("domain", sorted(search.LAST_RESORT_DOMAINS))
def test_blocked_subdomains(monkeypatch, domain):
    monkeypatch.setenv("TAVILY_API_KEY", "fixture")
    response = Mock()
    response.json.return_value = {"results": [{"url": f"https://blog.{domain}/item"}]}
    post = Mock(return_value=response)
    monkeypatch.setattr(search.requests, "post", post)
    assert search.search_tavily_results("example") == []
    assert domain in post.call_args.kwargs["json"]["exclude_domains"]


def test_authority_and_titles():
    assert search.authority_rank("https://pib.gov.in/item") == 1
    assert search.authority_rank("https://www.nature.com/item") == 1
    assert search.authority_rank("https://pib.gov.in.example.org/item") == 3
    heading = "Shared GPU capacity in India"
    for title in ("Press Release Page | Press Information Bureau", "Press Release: Press Information Bureau"):
        assert main._clean_title(title, "https://pib.gov.in/item", "# " + heading) == heading
    assert main._clean_title("ai_index_report_2026.pdf", "https://example.org/") == "AI Index Report 2026"
    assert main._clean_title("Bills 119sres564is.xml", "https://example.org/", heading + ". More.") == heading


def draft(claim):
    parts = ["# Study"]
    for i, heading in enumerate(REPORT_SECTIONS):
        parts.append("## " + heading)
        if i == 2:
            parts.append("| Metric | Source |\n|---|---|\n| Sensitivity 91% | [1] |\n| Specificity 85% | [1] |")
            parts.append("Analysis " * 215 + "[1].")
        parts.append("Evidence " * 215 + (claim if i == 0 else "[1]."))
    return "\n\n".join(parts)


def run(monkeypatch, sentence, evidence, replies):
    ask = Mock(side_effect=replies)
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setattr(verifier, "_complete", ask)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    source = {"url": "https://pib.gov.in/item", "snippet": evidence}
    body, review = verifier.verify_and_repair(draft(sentence), [source])
    return body, review, ask


def flagged(sentence, evidence, issue, score=9.5):
    return json.dumps({"score": score, "material_errors": [
        {"sentence": sentence, "cited_source": 1, "evidence_excerpt": evidence, "issue": issue}
    ]})


@pytest.mark.parametrize("sentence,evidence,reason,score", [
    ("Several models used imported GPUs [1].", "One model used imported GPUs.", "Scope inflation", 9.5),
    ("Delivery is due in 24 months [1].", "Delivery is targeted in about 24 months.", "Forecast became deadline", 7),
])
def test_targeted_revision(monkeypatch, sentence, evidence, reason, score):
    corrected = evidence.rstrip(".") + " [1]."
    body, result, ask = run(monkeypatch, sentence, evidence, [
        flagged(sentence, evidence, reason, score),
        json.dumps({"replacements": [corrected]}),
        '{"score":9.2,"material_errors":[]}',
    ])
    assert body == draft(corrected)
    assert result["score"] == 9.2 and result["flagged_claims"] == []
    assert ask.call_count == 3
    assert ask.call_args_list[0].args[0].startswith("groq/")
    payload = ask.call_args_list[1].args[2]
    assert payload["edits"] == [{"sentence": sentence, "source_ids": [1], "issue": reason}]
    assert payload["sources"][1]["excerpt"] == evidence
    assert ask.call_args_list[2].args[2]["report"] == body


@pytest.mark.parametrize("failure", [TimeoutError(), "invalid JSON", '{"score":13,"material_errors":[]}'])
def test_unavailable_review_keeps_draft(monkeypatch, failure):
    body, result, ask = run(monkeypatch, "Claim [1].", "Evidence", [failure])
    assert body == draft("Claim [1].")
    assert result["score"] is None and ask.call_count == 1


@pytest.mark.parametrize("recheck", [TimeoutError(), flagged("Revised [1].", "Evidence", "Still unsupported")])
def test_single_attempt_even_when_recheck_fails(monkeypatch, recheck):
    sentence = "Original [1]."
    body, result, ask = run(monkeypatch, sentence, "Evidence", [
        flagged(sentence, "Evidence", "Wrong scope", 6),
        '{"replacements":["Revised [1]."]}', recheck,
    ])
    assert ask.call_count == 3
    assert result["status"] == "needs_review"
    assert result["flagged_claims"][0]["sentence"] in body
    assert ("Revised" in body) == isinstance(recheck, str)


def test_guardrail_rejects_invalid_edit(monkeypatch):
    sentence = "Original [1]."
    body, result, ask = run(monkeypatch, sentence, "Evidence", [
        flagged(sentence, "Evidence", "Wrong scope"),
        json.dumps({"replacements": ["Extra " * 1900 + "[1]."]}),
    ])
    assert body == draft(sentence)
    assert ask.call_count == 2 and result["flagged_claims"]


def test_review_timeout_during_repair(monkeypatch):
    sentence = "Original [1]."
    body, result, ask = run(monkeypatch, sentence, "Evidence", [
        flagged(sentence, "Evidence", "Deadline unsupported", 6), TimeoutError(),
    ])
    assert body == draft(sentence)
    assert result["score"] == 6 and ask.call_count == 2


def test_clean_review_uses_one_lite_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    reply = Mock()
    reply.choices = [Mock(message=Mock(content='{"score":9,"material_errors":[]}'))]
    complete = Mock(return_value=reply)
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    body = draft("Claim [1].")
    sources = [{"url": "https://pib.gov.in/item", "snippet": "Approved evidence."}]
    text, result = verifier.verify_and_repair(body, sources)
    assert text == body and result["status"] == "passed"
    complete.assert_called_once()
    args = complete.call_args.kwargs
    assert args["model"] == verifier.LITE_MODEL and args["num_retries"] == 0
    assert json.loads(args["messages"][1]["content"])["sources"]["1"]["excerpt"] == "Approved evidence."


def test_high_authority_first_with_no_padding(monkeypatch, tmp_path):
    import asyncio

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APIFY_API_TOKEN", raising=False)
    monkeypatch.setattr(main, "_run_planner", lambda _: "[]")
    monkeypatch.setattr(main, "TARGET_SOURCES", 10)
    monkeypatch.setattr(main, "TOKEN_SAVER_MODE", True)
    async def online(session, url):
        return "ok", {}
    monkeypatch.setattr(search, "_probe", online)
    monkeypatch.setattr(main, "VERIFIED_SEARCH_SOURCES", {})
    monkeypatch.setattr(main, "VERIFIED_SEARCH_URLS", set())
    domains = ["example.org", "www.nature.com", "pib.gov.in", "blog.testbook.com"]

    def search_results(query, **kwargs):
        return [{"url": f"https://{host}/data", "domain": host, "title": "Research article",
                 "snippet": "Study findings for 2026", "query": query} for host in domains]

    monkeypatch.setattr(main, "search_tavily_results", search_results)
    asyncio.run(main._run_research_phase_token_saver("climate research"))
    assert list(main.VERIFIED_SEARCH_SOURCES) == [
        "https://www.nature.com/data", "https://pib.gov.in/data", "https://example.org/data"
    ]


def test_fenced_repair_uses_single_attempt(monkeypatch):
    original = "Original claim [1]."
    body, review, ask = run(monkeypatch, original, "Evidence", [
        flagged(original, "Evidence", "Wrong scope"),
        '```json\n{"replacements":["Revised claim [1]."]}\n```',
        '{"score":9.8,"material_errors":[]}',
    ])
    assert body == draft("Revised claim [1].")
    assert review["review_status"] == "completed"
    assert review["diagnostics"]["failed_attempts"] == []
    assert ask.call_count == 3


@pytest.mark.parametrize("bad,subtype", [
    ("invalid JSON private report", "malformed_json"),
    ("{}", "missing_field"),
    ('{"replacements":[]}', "invalid_value"),
    ('{"replacements":["Different citation [2]."]}', "invalid_value"),
    ('{"replacements":["x"],"private report":1}', "unexpected_field"),
])
def test_repair_validation_inside_fallback(monkeypatch, bad, subtype, caplog):
    original = "Private report [1]."
    fixed = "Corrected [1]."
    monkeypatch.setenv("WRITER_MODEL", "gemini/primary")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "groq/backup,groq/third,gemini/unused")
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    ask = Mock(side_effect=[flagged(original, "Private evidence", "Private reason"), bad,
                            json.dumps({"replacements": [fixed]}), '{"score":9.6,"material_errors":[]}'])
    monkeypatch.setattr(verifier, "_complete", ask)
    body, review = verifier.verify_and_repair(draft(original), [{"url": "https://example.edu", "snippet": "Private evidence"}])
    assert review["score"] == 9.6 and review["review_status"] == "completed"
    assert body == draft(fixed) and ask.call_count == 4
    assert [c.args[0] for c in ask.call_args_list[1:3]] == ["gemini/primary", "groq/backup"]
    attempt, = review["diagnostics"]["failed_attempts"]
    assert attempt["stage"] == "repair" and attempt["model"] == "gemini/primary"
    assert attempt["provider"] == "gemini" and attempt["error_subtype"] == subtype
    assert attempt["error_type"] == "ValidationError" and attempt["http_status"] is None
    assert attempt["repair_validation_reason"] == {
        "malformed_json": "malformed_json", "missing_field": "missing_revised_text",
        "unexpected_field": "malformed_edit_schema",
    }.get(subtype, "altered_citation" if "[2]" in bad else "replacement_count_mismatch")
    for secret in ("Private evidence", "Private report", "Private reason", "private report"):
        assert secret not in json.dumps(review["diagnostics"]) and secret not in caplog.text


@pytest.mark.parametrize("failure", ["repair", "recheck"])
def test_retained_draft_keeps_safe_diagnostics_and_compacted_ids(monkeypatch, failure):
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    original = "Approximately 50 million workers work remotely [5]."
    report = draft(original).replace("## Abstract\n\n", "## Abstract\n\nIntro [8, 4]. ")
    sources = [{"url": f"https://example.edu/{i}", "snippet": f"Private source {i}."} for i in range(1, 9)]
    monkeypatch.setattr(verifier, "report_guardrail", lambda out, _: (True, out.raw))
    replies = ['{"score":7.5,"material_errors":[]}']
    if failure == "recheck":
        replies.append('{"replacements":["A dated estimate is required [5]."]}')
    replies.append("not valid JSON")
    monkeypatch.setattr(verifier, "_complete", Mock(side_effect=replies))
    body, result = verifier.verify_and_repair(report, sources)
    assert body == report and result["score"] == 7.5
    exported, cited = main.compact_citations(body, sources, result)
    assert original.replace("[5]", "[3]") in exported and cited[2]["url"] == sources[4]["url"]
    diagnostics = result["diagnostics"]
    assert diagnostics["failed_attempts"][0]["stage"] == failure
    assert diagnostics["error_subtype"] == "malformed_json"
    for group in ("initial_warnings", "repair_targets", "final_warnings"):
        assert diagnostics[group] == [{"cited_source": 3, "code": "undated_population"}]
    finding, = result["flagged_claims"]
    assert finding["sentence"] in exported and finding["cited_source"] == 3
    assert finding["evidence_excerpt"] == "Private source 5."
    assert "Private source" not in json.dumps(diagnostics) and "workforce" not in json.dumps(diagnostics)


@pytest.mark.parametrize("event", ["conference", "meeting", "symposium", "convention"])
def test_national_event_does_not_mask_workforce_estimates(event):
    report = (f"| Response | 84.6% | Emergency medicine national {event} (SAEM21) | [1] |\n"
              "Approximately 50% of the workforce works remotely [1]. "
              "Around 50% of modern professionals work remotely [1].")
    evidence = {1: {"excerpt": "Response 84.6%. Employees 50%."}}
    flags = verifier.local_flags(report, evidence)
    assert flags == []  # Percentages alone are not population headcounts.
    assert verifier.undated_population_stat("Approximately 50 million workers work remotely.")
    assert not verifier.quantity_flags(report.splitlines()[0], evidence)


def test_commit_arg_does_not_bust_dependency_cache():
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    assert dockerfile.index("pip install") < dockerfile.index("ARG BUILD_COMMIT") < dockerfile.index("ENV BUILD_COMMIT")


def test_legacy_download_diagnostics_do_not_include_raw_claims():
    finding = {"sentence": "Private sentence", "issue": "Private reason",
               "evidence_excerpt": "Private evidence", "cited_source": 2}
    raw = {"diagnostics": {key: [finding] for key in ("initial_warnings", "repair_targets", "final_warnings")}}
    exported = verifier.review_metadata(raw)["diagnostics"]
    assert "Private" not in json.dumps(exported)
    assert exported["repair_targets"][0]["cited_source"] == 2
    assert finding["sentence"] == "Private sentence"


def test_repair_failure_shares_attempt_history_with_review(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "groq/backup,gemini/third,groq/fourth")
    monkeypatch.setenv("WRITER_MODEL", "gemini/primary")
    original = "Private draft [1]."
    ask = Mock(side_effect=["broken", flagged(original, "Evidence", "Scope"), "{", "{", "{"])
    monkeypatch.setattr(verifier, "_complete", ask)
    body, result = verifier.verify_and_repair(draft(original), [{"url": "https://example.edu", "snippet": "Evidence"}])
    assert body == draft(original) and ask.call_count == 5
    assert [entry["stage"] for entry in result["diagnostics"]["failed_attempts"]] == [
        "review", "repair", "repair", "repair"]


def test_local_repair_accepts_wrapping_and_adjacent_merge_only():
    first, second = "Short result [1].", "Another claim [2]."
    claims = [verifier.Claim(sentence=sentence, cited_source=i, evidence_excerpt="Proof", issue="Scope")
              for i, sentence in enumerate((first, second), 1)]
    merged = "Two findings\nwith limited scope [ 1, 2 ]."
    report = draft(first + " " + second)
    assert verifier._apply_repair(report, claims, 2, [merged]) == draft("Two findings with limited scope [1, 2].")
    for edit, reason in [("Changed [1].", "altered_citation"), ("Bad [1, 2, 9].", "altered_citation"),
                         ("## Heading [1, 2]", "altered_structure"), (" ", "missing_revised_text")]:
        with pytest.raises(verifier.RepairValidationError) as caught:
            verifier._apply_repair(report, claims, 2, [edit])
        assert verifier._failure(caught.value)["repair_validation_reason"] == reason
    with pytest.raises(verifier.RepairValidationError) as mismatch:
        verifier._apply_repair(draft(first + " Unflagged text. " + second), claims, 2, [merged])
    assert mismatch.value.reason == "replacement_count_mismatch"
