"""Regression coverage for grouped citations in the writer guardrail."""

import re
import unittest
from types import SimpleNamespace

from backend.tasks.crew_tasks import REPORT_SECTIONS, prose_word_count, report_guardrail


def grouped_report():
    sections = []
    citations = (
        ["[3, 9]"], ["[2, 7]"], ["[2, 4, 5, 6, 8]", "[2,7]"],
        ["[1, 3, 9, 10]"], ["[3, 9]"],
    )
    for heading, groups in zip(REPORT_SECTIONS, citations):
        sections.append(f"## {heading}")
        if heading == REPORT_SECTIONS[2]:
            sections.append(
                "| Metric | Source |\n"
                "| --- | --- |\n"
                "| Accuracy 89% | [2, 7] |\n"
                "| Cost USD 100 | [2, 4, 5, 6, 8] |"
            )
        for group in groups:
            sections.append("Evidence " * 250 + group + ".")
    return "# Research\n\n" + "\n\n".join(sections)


class ReportCitationTests(unittest.TestCase):
    def test_grouped_citations_in_every_section_and_table(self):
        report = grouped_report()
        valid, message = report_guardrail(SimpleNamespace(raw=report), 10)
        self.assertTrue(valid, message)

    def test_grouped_citations_do_not_inflate_prose_count(self):
        self.assertEqual(prose_word_count(grouped_report()), 1500)
        self.assertEqual(prose_word_count("One [1, 3, 9, 10] two [1], [2]."), 2)

    def test_out_of_range_number_inside_group(self):
        report = grouped_report().replace("[2, 7]", "[2, 99]", 1)
        valid, message = report_guardrail(SimpleNamespace(raw=report), 10)
        self.assertFalse(valid)
        self.assertIn("unapproved citations [99]", message)
        self.assertNotIn("missing sources", message)

    def test_outcomes_require_more_than_study_size(self):
        report = grouped_report().replace("| Metric |", "| Measured outcome |")
        for cell in ("30 individuals", "N=6,031 casenotes across 100 cases", "Response rate of 78%", "65% responded"):
            valid, issue = report_guardrail(SimpleNamespace(raw=report.replace("Accuracy 89%", cell)), 10)
            self.assertFalse(valid, cell)
            self.assertIn("sample size or survey participation", issue)
        for cell in ("Growth rate of 1.87", "Resignations fell 33%", "N=30 individuals, accuracy 82%"):
            valid, issue = report_guardrail(SimpleNamespace(raw=report.replace("Accuracy 89%", cell)), 10)
            self.assertTrue(valid, issue)

    def test_dimensionless_outcome_and_period_feedback(self):
        report = grouped_report().replace("| Metric | Source |", "| Dimension | Measured outcome | Scope | Source |").replace(
            "| --- | --- |", "| --- | --- | --- | --- |").replace(
            "| Accuracy 89% | [2, 7] |",
            "| Historical GDP Decline | Growth rate of 1.87 | Observed deceleration ending in 2020 | [1] |").replace(
            "| Cost USD 100 |", "| Spending | Cost USD 100 | National |")
        for value in ("Growth rate of 1.87", "Index score of 0.84", "Ratio of 2.2", "from 8.15 to 1.87"):
            valid, message = report_guardrail(SimpleNamespace(raw=report.replace("Growth rate of 1.87", value)), 10)
            self.assertTrue(valid, message)
        for value in ("FY 2025-26", "2020", "July 2026", "2026-07-09"):
            invalid = report.replace("Historical GDP Decline | Growth rate of 1.87 | Observed deceleration ending in 2020 | [1]",
                                     f"Timeline | {value} | National | [2]")
            valid, message = report_guardrail(SimpleNamespace(raw=invalid), 10)
            self.assertFalse(valid)
            self.assertIn("contains only a date/period", message)
            self.assertIn("omit this row", message)

    def test_word_count_tolerance_and_actionable_feedback(self):
        for count in (949, 950, 1501, 1850, 1851):
            # Vary the abstract independently so the longest section is known.
            report = grouped_report().replace("Evidence " * 250, "Evidence " * 100)
            report = report.replace("## Abstract\n\n", "## Abstract\n\n" + "Added " * (count - 600))
            self.assertEqual(prose_word_count(report), count)
            valid, message = report_guardrail(SimpleNamespace(raw=report), 10)
            self.assertEqual(valid, 950 <= count <= 1850, message)
            if not valid:
                self.assertIn("1,300-word target", message)
                self.assertIn("add 351" if count == 949 else "trim 551", message)
                self.assertIn("Longest section: Abstract", message)

    def test_optional_group_member(self):
        report = grouped_report().replace("[1, 3, 9, 10]", "[1, 3, 9]")
        valid, message = report_guardrail(SimpleNamespace(raw=report), 10)
        self.assertTrue(valid, message)

    def test_threshold_and_minimum(self):
        for count, used, expected in [(10, 5, True), (10, 6, True), (10, 7, True),
                                      (10, 10, True), (10, 4, False), (6, 5, True),
                                      (6, 4, False), (5, 4, False), (4, 4, True), (4, 3, False), (11, 11, False)]:
            numbers = ", ".join(map(str, range(1, used + 1)))
            report = re.sub(r"\[[\d, ]+\]", f"[{numbers}]", grouped_report())
            valid, message = report_guardrail(SimpleNamespace(raw=report), count)
            self.assertEqual(valid, expected, message)

    def test_coverage_cannot_mask_unattributed_paragraph_or_row(self):
        report = grouped_report()
        for invalid in (report.replace("| Accuracy 89% | [2, 7] |", "| Accuracy 89% | |"),
                        report.replace("[3, 9].", ".", 1),
                        report.replace("| Metric |", "Uncited finding.\n\n| Metric |")):
            self.assertFalse(report_guardrail(SimpleNamespace(raw=invalid), 10)[0])

    def test_no_dates_only_or_generic_filler(self):
        for bad in ("Punjab, India", "February 2023 to January 2024 in rural Punjab"):
            report = grouped_report().replace("| Accuracy 89% |", f"| {bad} |")
            valid, reason = report_guardrail(SimpleNamespace(raw=report), 10)
            self.assertFalse(valid)
            self.assertIn("measured outcome", reason)
        report = grouped_report().replace("Evidence " * 8, "Identifying gaps requires further investigation. ", 1)
        valid, reason = report_guardrail(SimpleNamespace(raw=report), 10)
        self.assertFalse(valid)
        self.assertIn("generic gap", reason)

def test_writer_retry_receives_feedback_and_repeated_draft(tmp_path):
    from pathlib import Path
    from unittest.mock import Mock
    from crewai.tasks.task_output import TaskOutput
    from backend.tasks.crew_tasks import ResearchCrewTasks

    factory = ResearchCrewTasks(Path(__file__).resolve().parents[1] / "backend/config")
    task = factory.report_writing_task(None, str(tmp_path / "draft.md"), 10)
    valid = grouped_report()
    too_long = valid + " Added" * 351
    original = TaskOutput(description="Write report", expected_output="Paper", raw=too_long, agent="Writer")
    agent = Mock(role="Writer", verbose=False, last_messages=[])
    agent.execute_task.side_effect = [too_long, valid]
    result = task._invoke_guardrail_function(original, agent, [], task.guardrail)
    assert result.raw == valid
    first, second = [call.kwargs["context"] for call in agent.execute_task.call_args_list]
    assert "trim 551" in first and too_long in first
    assert "repeated the rejected draft verbatim" in second and "trim 551" in second
