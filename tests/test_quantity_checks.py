from unittest.mock import Mock

import pytest

from backend.tasks.quantity_checks import quantity_flags
from backend.tasks import claim_verifier as verifier


def checks(draft, excerpt):
    return quantity_flags(draft + " [1].", {1: {"excerpt": excerpt}})


@pytest.mark.parametrize("claim,source,kind", [
    ("The model has 106 parameters", "The model has 106B parameters.", "scale"),
    ("The project costs 3 million", "Project costs 3 billion.", "scale"),
    ("The project costs 7 crore", "The project costs 7 lakh.", "scale"),
    ("The cost was $4 trillion", "The cost was $4 billion.", "scale"),
    ("The project cost $50", "The project cost \u20b950.", "unit"),
    ("Production was 8 TWh", "Capacity was 8 GW.", "unit"),
    ("Performance reached 80%", "Capacity was 80 GW.", "unit"),
    ("They deployed 90 GPUs", "They secured 90 GPU-hours.", "unit"),
    ("Opened 2026-07-20", "Opened 2026-07-21.", "date"),
    ("Opened on 12 June 2025", "Opened on June 13, 2025.", "date"),
    ("Testing began in 2024", "Testing began in 2023.", "date"),
    ("Testing began in July 2025", "Testing began in June 2025.", "date"),
    ("The rate was 22.8%", "The rate was 21.8%.", "value"),
    ("The team spent $5 million", "Funding of $5 million was approved.", "status"),
    ("The team achieved 500 GPUs", "The target is 500 GPUs.", "status"),
    ("They deployed 8 GPUs", "The register listed 8 GPUs.", "status"),
    ("The plant completed 20 million chips", "It expects to make 20 million chips.", "status"),
    ("The plant assembled 25 million chips", "Projected output is 25 million chips.", "status"),
])
def test_discrepancy(claim, source, kind):
    result = checks(claim, source)
    assert len(result) == 1
    assert result[0]["check_type"] == kind
    assert result[0]["sentence"] == claim + " [1]."
    assert result[0]["cited_source"] == 1 and result[0]["evidence_excerpt"] == source


def test_equivalent_units_citations_and_references():
    evidence = {1: {"excerpt": "Projected 1 billion chips in 2027."},
                2: {"excerpt": "Delivered 100 crore chips in 2027."}}
    assert not quantity_flags("Delivered 1,000 million chips in 2027 [1, 2].", evidence)
    assert not quantity_flags("Projected 1 billion chips by 2027 [1].", evidence)
    assert not quantity_flags("## References\n1. Title 2020 [2]", evidence)
    findings = quantity_flags("Delivered 1 billion chips [1]. Measured 1 billion chips [2].", evidence)
    assert len(findings) == 1 and findings[0]["sentence"] == "Delivered 1 billion chips [1]."


def test_table_forecast():
    row = "| Products | Tens of millions of chips tested | 2026 | [1] |"
    found = quantity_flags(row, {1: {"excerpt": "We expect tens of millions of chips in 2026."}})
    assert found[0]["check_type"] == "status" and found[0]["sentence"] == row


def test_bad_request_metadata_and_redaction(monkeypatch, caplog):
    class BadRequestError(Exception):
        status_code = 400
        body = {"error": {"code": "json_validate_failed", "failed_generation": "private draft"}}

    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setenv("GROQ_API_KEY", "fake-secret")
    monkeypatch.setenv("PLANNER_MODEL", "groq/test-model")
    complete = Mock(side_effect=BadRequestError("private draft fake-secret"))
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    draft = "private draft spent $10 million [1]."
    body, review = verifier.verify_and_repair(draft, [{"url": "https://example.org", "snippet": "Approved $10 million."}])
    assert body == draft and complete.call_count == 2
    assert review["review_status"] == "needs_review"
    assert review["flagged_claims"][0]["check_type"] == "status"
    diagnostics = review["diagnostics"]
    assert diagnostics["error_type"] == "BadRequestError"
    assert diagnostics["error_code"] == "json_validate_failed" and diagnostics["http_status"] == 400
    assert diagnostics["provider"] == "groq" and diagnostics["model"] == "groq/test-model"
    chars = sum(len(m["content"]) for m in complete.call_args.kwargs["messages"])
    assert diagnostics["request_chars"] == chars
    assert diagnostics["approx_input_tokens"] == (chars + 3) // 4
    for secret in ("private draft", "fake-secret"):
        assert secret not in caplog.text and secret not in str({k: v for k, v in diagnostics.items() if not k.endswith("_warnings")})


def test_local_warnings_cannot_be_overridden_by_high_score(monkeypatch):
    ask = Mock(return_value='{"score":10,"material_errors":[]}')
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setattr(verifier, "_complete", ask)
    _, result = verifier.verify_and_repair("Deployed 12 GPUs [1].",
                                         [{"url": "https://example.org", "snippet": "Listed 12 GPUs."}])
    assert ask.call_count == 2  # one review and one bounded repair attempt
    assert result["review_status"] == "needs_review"
    assert verifier.review_metadata({"status": "unavailable"})["review_status"] == "review_unavailable"
    assert verifier.review_metadata({"status": "passed", "score": 9})["review_status"] == "completed"


def test_forecast_scope_and_spending():
    assert not checks("Opened on 12 June 2025", "Opened June 12, 2025.")
    assert not checks("The plant has opened, targeting 20 million units", "It expects 20 million units.")
    assert not checks("The program allocated Rs. 1,25,000 crore", "Approved Rs. 1,25,000 crore.")
    assert not checks("The program spent 1 crore", "The program spent 10 million.")
    assert not checks("Listed capacity was 500 GPUs", "The agency listed 500 GPUs.")


def test_pdf_review_subject():
    from backend.pdf_exporter import generate_report_pdf
    pdf = generate_report_pdf("Study", "# Study\n\nDraft.", {"review_status": "review_unavailable"})
    assert pdf.startswith(b"%PDF") and b"review_unavailable" in pdf


def test_saved_reports_replay_offline():
    from eval_runs.replay_checks import ERRORS, replay
    for name, labels in ERRORS.items():
        style_lines = set()
        caught, missed, wrong, extra, findings = replay(name, style_lines=style_lines)
        assert style_lines == ({8, 10, 22, 24, 29, 31} if name == "holdout" else set())
        assert caught | missed == set(labels)
        assert not wrong and not extra
        if name == "iter_3":
            assert (9, "scale") in caught and (20, "status") in caught


def test_approved_and_listed_balances_have_distinct_status():
    assert not checks("The agency approved 15 crore", "The agency approved 15 crore.")
    assert not checks("The budget projected 10 million", "The budget projected 10 million.")
    assert checks("The team spent 15 crore", "The agency approved 15 crore.")[0]["check_type"] == "status"
    assert checks("They deployed 300 GPUs", "The register listed 300 GPUs.")[0]["check_type"] == "status"


def test_recheck_failure_preserves_prior_review(monkeypatch):
    responses = Mock(side_effect=['{"score":8,"material_errors":[{"sentence":"Claim [1].",'
                                  '"cited_source":1,"evidence_excerpt":"Evidence","issue":"Scope"}]}',
                                  TimeoutError()])
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "")
    monkeypatch.setattr(verifier, "_complete", responses)
    monkeypatch.setattr(verifier, "_repair", lambda *args: "Revised [1].")
    body, review = verifier.verify_and_repair("Claim [1].", [{"url": "https://example.org", "snippet": "Evidence"}])
    assert body == "Claim [1]." and review["review_status"] == "needs_review"
    assert review["diagnostics"]["stage"] == "recheck" and review["score"] == 8


def test_recovered_provider_failure_is_recorded(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("PLANNER_MODEL", "groq/test-model")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", "gemini/lite")
    reply = Mock()
    reply.choices = [Mock(message=Mock(content='{"score":9,"material_errors":[]}'))]
    complete = Mock(side_effect=[TimeoutError("private"), reply])
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    _, review = verifier.verify_and_repair("Text [1].", [{"url": "https://example.org", "snippet": "Evidence."}])
    assert complete.call_count == 2 and review["review_status"] == "completed"
    assert review["diagnostics"]["provider"] == "gemini"
    assert review["diagnostics"]["failed_attempts"][0]["error_type"] == "TimeoutError"
    assert review["diagnostics"]["failed_attempts"][0]["provider"] == "groq"


def run_mock_review(monkeypatch, replies, chain="gemini/test-lite,groq/third"):
    monkeypatch.setenv("GROQ_API_KEY", "fixture-key")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-gemini")
    monkeypatch.setenv("PLANNER_MODEL", "groq/openai/gpt-oss-20b")
    monkeypatch.setenv("WRITER_FALLBACK_MODELS", chain)
    complete = Mock(side_effect=replies)
    monkeypatch.setattr(verifier.litellm, "completion", complete)
    _, review = verifier.verify_and_repair("Confidential paper [1].",
        [{"url": "https://example.edu", "snippet": "Sensitive excerpt. " * 45}])
    return complete, review


def rejection(code, status=400):
    error = Exception("fixture-key Confidential paper")
    error.status_code = status
    error.response = Mock()
    error.response.json.return_value = {"error": {"code": code, "type": "invalid_request_error",
                                                  "failed_generation": "Sensitive excerpt"}}
    return error


@pytest.mark.parametrize("code", ["json_validate_failed", "context_length_exceeded"])
def test_verifier_recovers_once_from_recognized_bad_request(monkeypatch, caplog, code):
    reply = Mock()
    reply.choices = [Mock(message=Mock(content='{"score":9,"material_errors":[]}'))]
    complete, review = run_mock_review(monkeypatch, [rejection(code), reply])
    assert review["review_status"] == "completed"
    first, second = [c.kwargs for c in complete.call_args_list]
    assert first["model"] == "groq/openai/gpt-oss-20b"
    assert second["model"] == (first["model"] if code == "json_validate_failed" else "gemini/test-lite")
    assert (len(second["messages"][1]["content"]) < len(first["messages"][1]["content"])) == (code == "context_length_exceeded")
    failure, = review["diagnostics"]["failed_attempts"]
    assert failure["model"] == first["model"] and failure["error_subtype"] == code
    assert "fixture-key" not in caplog.text and "Confidential paper" not in caplog.text


@pytest.mark.parametrize("status,code", [(400, "invalid_request_error"), (400, "unsupported_parameter"),
                                         (400, "model_decommissioned"), (401, "authentication_error"),
                                         (403, "json_validate_failed"), (400, "unknown-fixture-key")])
def test_terminal_rejections_are_redacted(monkeypatch, caplog, status, code):
    complete, review = run_mock_review(monkeypatch, [rejection(code, status)])
    complete.assert_called_once()
    assert review["review_status"] == "review_unavailable"
    assert review["diagnostics"]["error_subtype"] == (code if code != "unknown-fixture-key" else "invalid_request_error")
    for value in ("fixture-key", "Confidential paper", "Sensitive excerpt"):
        assert value not in str(review) and value not in caplog.text


def test_one_fallback_with_two_configured_models(monkeypatch):
    complete, review = run_mock_review(monkeypatch, [rejection("json_validate_failed"), rejection("rate_limit_exceeded", 429),
                                                      rejection("rate_limit_exceeded", 429)], "gemini/test-lite")
    assert complete.call_count == 3 and review["review_status"] == "review_unavailable"
    assert [f["error_subtype"] for f in review["diagnostics"]["failed_attempts"]] == [
        "json_validate_failed", "rate_limit_exceeded", "rate_limit_exceeded"]


def test_wrapped_provider_code_preserves_terminal_http_status():
    outer = Exception("private")
    outer.status_code = 403
    outer.__cause__ = rejection("json_validate_failed")
    assert verifier.provider_error(outer) == (403, "json_validate_failed")


def test_json_body_subtype_uses_only_structured_fields():
    error = Exception("json_validate_failed")
    error.status_code = 400
    error.body = '{"error":{"type":"invalid_request_error","message":"json_validate_failed"}}'
    assert verifier.provider_error(error) == (400, "invalid_request_error")
    error.body = '{"error":{"type":"invalid_request_error","code":"context_length_exceeded"}}'
    assert verifier.provider_error(error) == (400, "context_length_exceeded")


def model_reply(content):
    answer = Mock()
    answer.choices = [Mock(message=Mock(content=content))]
    return answer


@pytest.mark.parametrize("content,score,state", [
    ('{"score":"9/10","material_errors":[]}', 9, "completed"),
    ('{"score":"95/100","material_errors":[]}', 9.5, "completed"),
    ('{"score":"92%","material_errors":[]}', 9.2, "completed"),
    ('```json\n{"score":"8.5","material_errors":[]}\n```', 8.5, "needs_review"),
    ('{"metadata":{"provider":"fixture"},"review":{"score":"9.25","material_errors":null}}', 9.25, "completed"),
    ('JSON: {"score":10,"material_errors":[]}', 10, "completed"),
    ('Here is the JSON:\n```json\n{"score":"9.0","material_errors":[]}\n```', 9, "completed"),
])
def test_normalized_fallback_review(monkeypatch, content, score, state):
    complete, result = run_mock_review(monkeypatch, [rejection("json_validate_failed"), model_reply(content)])
    assert complete.call_count == 2
    assert result["score"] == score and result["review_status"] == state
    first, = result["diagnostics"]["failed_attempts"]
    assert first["error_subtype"] == "json_validate_failed"


@pytest.mark.parametrize("content,category", [
    ("", "malformed_json"), (None, "malformed_json"), ("{", "malformed_json"),
    ("{}", "missing_field"), ('{"score":10}', "missing_field"),
    ('{"material_errors":[]}', "missing_field"),
    ('{"score":"9/11","material_errors":[]}', "invalid_value"),
    ('{"score":true,"material_errors":[]}', "invalid_value"),
    ('{"score":11,"material_errors":[]}', "invalid_value"),
    ('{"score":5,"score":10,"material_errors":[]}', "invalid_value"),
    ('{"score":9,"material_errors":[{}]}', "missing_field"),
    ('{"score":9,"material_errors":[],"Confidential paper":"Sensitive excerpt"}', "unexpected_field"),
    ('{"score":10,"material_errors":[]} {"score":0}', "malformed_json"),
])
def test_unavailable_after_plain_and_fallback_rejections(monkeypatch, caplog, content, category):
    complete, result = run_mock_review(monkeypatch, [
        rejection("json_validate_failed"), model_reply(content), model_reply(content)], "gemini/test-lite")
    assert complete.call_count == 3
    assert result["score"] is None and result["review_status"] == "review_unavailable"
    first, plain, second = result["diagnostics"]["failed_attempts"]
    assert plain["response_mode"] == "plain_json" and plain["validation_category"] == category
    assert first["provider"] == "groq" and first["error_subtype"] == "json_validate_failed"
    assert second["model"] == "gemini/test-lite"
    assert second["error_subtype"] == second["validation_category"] == category
    assert second["http_status"] is None
    for secret in ("fixture-key", "fixture-gemini", "Confidential paper", "Sensitive excerpt", verifier.REVIEW_PROMPT):
        assert secret not in str(result) and secret not in caplog.text


def test_final_model_can_recover_after_local_validation_failure(monkeypatch):
    complete, result = run_mock_review(monkeypatch, [
        rejection("json_validate_failed"), model_reply('{"score":8}'), model_reply('{"score":8}'),
        model_reply('{"score":9.3,"material_errors":[]}')])
    assert result["review_status"] == "completed" and result["score"] == 9.3
    assert [c.kwargs["model"] for c in complete.call_args_list] == [
        "groq/openai/gpt-oss-20b", "groq/openai/gpt-oss-20b", "gemini/test-lite", "groq/third"]
    assert [a["error_subtype"] for a in result["diagnostics"]["failed_attempts"]] == [
        "json_validate_failed", "missing_field", "missing_field"]


def test_verifier_stops_after_two_switches(monkeypatch):
    complete, result = run_mock_review(monkeypatch, [
        model_reply("broken"), model_reply("{}"), model_reply('{"score":-1,"material_errors":[]}')
    ], "gemini/test-lite,groq/third,gemini/fourth")
    assert complete.call_count == 3 and result["review_status"] == "review_unavailable"
    assert [a["error_subtype"] for a in result["diagnostics"]["failed_attempts"]] == [
        "malformed_json", "missing_field", "invalid_value"]


@pytest.mark.parametrize("n", ["198025.76", "1128.14", "1,98,025.76"])
def test_crore_amounts_keep_pdf_header_scale(n):
    assert not checks(f"Expense was {n} crores", f"(In {chr(96)} crores) Actual 2024-25 {n} ...")
    assert not checks(f"Expense was Rs. {n} crores", f"Allocated \u20b9{n} crore.")
    assert checks(f"Expense was {n} crores", f"Expense was {n} lakh.")[0]["check_type"] == "scale"


@pytest.mark.parametrize("term", ["exceeded", "exceeding", "over", "more than", "above"])
def test_equivalent_lower_bounds(term):
    assert not checks(f"Pay {term} 50%", "Pay was over 50%.")
    assert checks("Pay was 50%", f"Pay {term} 50%.")[0]["check_type"] == "dropped_bound"


def test_verifier_normalizes_only_explicit_scales_and_single_source():
    errors = [{"sentence": "Confidential paper [1].", "cited_source": "[1]",
               "evidence_excerpt": "Sensitive excerpt.", "issue": "Check scope."}]
    import json

    validated = verifier._parse_review(json.dumps({"score": "85/100", "material_errors": errors}),
                                       errors[0]["sentence"], {1: {"excerpt": errors[0]["evidence_excerpt"]}})
    assert validated.score == 8.5 and validated.material_errors[0].cited_source == 1
    with pytest.raises(ValueError):
        verifier._parse_review('{"score":85,"material_errors":[]}', "", {})


def test_default_and_legacy_verifier_chains(monkeypatch):
    from backend.agents import crew_agents
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    for chain in (None, "gemini/test-lite,groq/llama-3.3-70b-versatile,groq/openai/gpt-oss-120b"):
        if chain is None:
            monkeypatch.delenv("WRITER_FALLBACK_MODELS", raising=False)
        else:
            monkeypatch.setenv("WRITER_FALLBACK_MODELS", chain)
        seen = []

        def attempt(model):
            seen.append(model)
            if len(seen) < 3:
                raise TimeoutError()
            return "done"

        assert crew_agents.with_model_fallback("Claim Verifier", "groq/openai/gpt-oss-20b", attempt) == "done"
        assert "groq/llama-3.3-70b-versatile" not in seen
        assert seen[-1] == "groq/openai/gpt-oss-120b"


def test_invalid_score_diagnostic_has_safe_field_only():
    with pytest.raises(ValueError) as failure:
        verifier._parse_review('{"score":"private text","material_errors":[]}', "", {})
    diagnostic = verifier._failure(failure.value)
    assert diagnostic["validation_field"] == "score"
    assert "private text" not in str(diagnostic)


def test_lakh_crore_rupee_conversions():
    assert not checks("The cost was Rs 1 lakh crore", "The cost was \u20b91,00,000 crores.")
    assert not checks("Expenses exceeded 50%", "Expenses were above 50%.")
    assert checks("Expenses fell below 50%", "Expenses exceeded 50%.")[0]["check_type"] == "comparator"
    assert checks("Expenses were 198025.76", "Expenses were 198025.76 crore.")[0]["check_type"] == "scale"


@pytest.mark.parametrize("claim,source,kind", [
    ("Attrition fell 33.0%", "Attrition fell 33%.", "precision"),
    ("Usage was sixty-eight percent", "Usage was 68%.", "written_statistic"),
    ("The coefficient was zero point two six", "The coefficient was 0.26.", "written_statistic"),
    ("The gain was twelve point eighty-three percent", "The gain was 12.83%.", "written_statistic"),
    ("This proves that hours fell", "A cross-sectional survey reported an association.", "causal_overclaim"),
    ("This guarantees retention", "Conceptual framework.", "causal_overclaim"),
    ("The design establishes causality", "An observational association.", "causal_overclaim"),
    ("This directly causes resignations", "A survey.", "causal_overclaim"),
])
def test_statistical_grounding(claim, source, kind):
    flag, = checks(claim, source)
    assert flag["check_type"] == kind and flag["cited_source"] == 1


@pytest.mark.parametrize("claim,source", [
    ("Attrition fell 33%", "Attrition fell 33%."),
    ("Usage was 60.0%", "Usage was 60.0%."),
    ("The coefficient was 0.26, p < 0.001", "The coefficient was 0.26, p < 0.001."),
    ("The survey does not prove that work improved", "A survey found a correlation."),
    ("This proves that output rose", "A randomized controlled trial of survey participants."),
])
def test_exact_statistics_and_qualified_language(claim, source):
    assert not checks(claim, source)
