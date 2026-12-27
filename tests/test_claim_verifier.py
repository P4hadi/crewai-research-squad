import json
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
    assert search.authority_rank("https://www.nature.com/item") == 2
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
    monkeypatch.setattr(verifier, "_ask", ask)
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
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
    assert payload == {"edits": [{"sentence": sentence, "excerpts": {1: evidence}, "issue": reason}]}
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
        json.dumps({"replacements": ["Extra " * 240 + "[1]."]}),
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
    monkeypatch.setattr(main, "VERIFIED_SEARCH_SOURCES", {})
    monkeypatch.setattr(main, "VERIFIED_SEARCH_URLS", set())
    domains = ["example.org", "www.nature.com", "pib.gov.in", "blog.testbook.com"]

    def search_results(query):
        return [{"url": f"https://{host}/data", "domain": host, "title": "Research article",
                 "snippet": "Study findings for 2026", "query": query} for host in domains]

    monkeypatch.setattr(main, "search_tavily_results", search_results)
    asyncio.run(main._run_research_phase_token_saver("climate research"))
    assert list(main.VERIFIED_SEARCH_SOURCES) == [
        "https://pib.gov.in/data", "https://www.nature.com/data", "https://example.org/data"
    ]


def test_long_review_routes_once_with_all_evidence(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    calls = []

    def ask(model, prompt, payload):
        calls.append((model, payload["sources"]))
        return '{"score": 9, "material_errors": []}'

    monkeypatch.setattr(verifier, "_ask", ask)
    evidence = {1: {"excerpt": "evidence " * 1000}}
    verifier._review("A long article. " * 600, evidence)
    assert calls == [(verifier.LITE_MODEL, evidence)]


def test_generic_summary_and_social_source():
    assert "linkedin.com" in search.DEFAULT_BLOCKED_DOMAINS
    assert search.clean_title("Executive Summary", "https://example.org/report.pdf",
                              "Regional trends in manufacturing output.") != "Executive Summary"
