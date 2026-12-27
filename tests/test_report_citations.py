"""Regression coverage for grouped citations in the writer guardrail."""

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
                "| Accuracy | [2, 7] |\n"
                "| Cost | [2, 4, 5, 6, 8] |"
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

    def test_missing_group_member(self):
        report = grouped_report().replace("[1, 3, 9, 10]", "[1, 3, 9]")
        valid, message = report_guardrail(SimpleNamespace(raw=report), 10)
        self.assertFalse(valid)
        self.assertIn("missing sources [10]", message)
