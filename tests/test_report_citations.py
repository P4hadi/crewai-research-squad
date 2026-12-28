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
