"""Task definitions and inter-task context chaining."""

import re
from pathlib import Path
from typing import Any, Dict
import yaml
from crewai import Agent, Task

from backend.tools.search_tools import MIN_SOURCES, MAX_SOURCES


def load_yaml_config(file_path: Path) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


NUMERIC_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def citation_ids(text: str) -> set[int]:
    """Read both [1], [2] and [1, 2] as citations to the same sources."""
    return {int(number) for group in NUMERIC_CITATION.findall(text) for number in group.split(",")}


def prose_word_count(text: str) -> int:
    """Count prose separately from Markdown structure and numeric citations."""
    body = re.split(r"(?im)^#{2,3}\s+References\b", text, maxsplit=1)[0]
    prose = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith(("#", "|")))
    prose = re.sub(r"https?://\S+", "", prose)
    prose = NUMERIC_CITATION.sub(" ", prose)
    return len(re.findall(r"\b\w+(?:[.â€™'-]\w+)*\b", prose))


def normalize_percentages(text: str) -> str:
    """Format numeric percentages only; preserve percentage-point measurements."""
    return re.sub(r"(?i)(?<![\w.])(\d+(?:,\d{3})*(?:\.\d+)?)\s+percent\b", r"\1%", text)


def strip_prose_footnotes(text: str) -> str:
    """Remove source-heading footnotes without erasing ordinary physical unit exponents."""
    units = {"mmol", "mol", "kpa", "mpa", "ghz", "mhz", "khz"}
    def strip(match):
        word = match[1]
        return match[0] if word.casefold() in units else word
    return re.sub(r"\b([A-Za-z][A-Za-z0-9'-]{2,})[\u00b9\u00b2\u00b3\u2020\u2021]+(?=\s|[;,:.)\]]|$)",
                  strip, text)


METHODOLOGY_RULES = """
For multi-pillar topics, include every requested pillar with approved numeric
outcomes in the comparison table, maximum two rows per pillar. State evidence
gaps in prose. Capacity is not generation efficiency. Preserve exact model
geography and baseline, tariff conditions, currency and benchmark year.
Preserve "no significant difference" verbatim. Report N only for a documented
sample. Never infer it from acreage, capacity or population totals, or invent
plant-count equivalents. Label coursework and extension summaries as secondary.
For university_news and institutional_portal summaries, keep each underlying
study's authors, location, sample size, period and metric scope together. Never
merge different studies in a claim or table row. Use at most one row per secondary
summary when primary studies are available. Each Measured outcome must quantify
an empirical or modeled result for a requested pillar. Laboratory or simulator
validation error is a limitation, never a standalone outcome row.
Use the supplied evidence_type and title: industry articles, news/blog posts,
market reports, and presentations are not experimental studies. Label them by
their actual type and year. Integrate publication years within sentences; never
append repetitive clauses such as ", according to a 2026 study [3]".
Prefer Tier 1-2 primary empirical sources for comparison rows when available;
never derive every comparison row from one Tier 3 article. Reconcile conflicting
baselines, theoretical ceilings versus achieved values, and cost estimates before
drawing conclusions. Check "double", "twice", and "half" arithmetically. Keep
cell-level prototype results distinct from vehicle pack performance and range.
Every comparison-table Measured outcome must directly answer a requested topic
pillar (e.g., capture efficiency/rate or cost per tonne), never standalone background
sector emission shares, feedstock purity, impurity limits or participant counts.
Preserve per tonne CO2 captured vs per tonne CO2 avoided, currency and price year;
if a price year is unknown, say so rather than imply current prices. Preserve "some
commercial systems" rather than "all". Do not extrapolate aviation or another
sector's modeled economics to heavy industry or to all projects.
Valid complements may be explicitly derived: 40%-50% captured implies 50%-60%
remaining. Label calculations as derived; never change their underlying denominator.

Employee retention/turnover concerns workers staying or leaving; employer policy
continuation concerns organizations retaining a schedule. Never substitute policy
continuation for a requested worker-retention endpoint. If no worker outcome is
available, explicitly state that gap without inventing one.
Preserve measurement instruments: Jira issue tracking is not git/repository commit
timestamps. Objective logs are not participant self-reports; perceived meeting
reductions do not establish measured time savings or actual hours worked.
Distinguish any association from a dose-response association with larger changes:
both group and individual associations may exist while only individual dose response
is supported. Non-significance does not prove equivalence or non-inferiority; report
uncertainty and whether an equivalence/non-inferiority margin was actually tested.
Preserve exact population and denominator nouns verbatim: clinical-AI trials are
not LLM applications or trial endpoints. Distinguish general AI evidence from
LLM-specific evidence. A presentation's general workflow caution is not a measured
longitudinal finding about the same trial cohort.
Publication year is not study-conduct or data-collection year: use "published in
2026" or "a 2026 study", never "conducted in 2026" unless evidence explicitly
states that data collection occurred then. Include publication year once per
citing paragraph and table row, not in every sentence.
Label evidence types explicitly in prose and table Scope and status: preprint,
presentation, qualitative probe study, retrospective benchmark, narrative review.
Real clinical notes used in retrospective simulations are not prospective clinical
workflows. Preserve hedges such as "generally" rather than "consistently" when
contrary cases exist. Identify error bars (e.g., SD) only when specified by the
source; do not infer statistical significance from unequal means.
Use numeric percentages with %, such as 92%, never "92 percent".
Operational aims to eliminate meetings, overhead or bureaucratic waste are not by
themselves assertions that an intervention proves causality.
"""


REPORT_SECTIONS = (
    "Abstract",
    "Key Technical Trends & Empirical Findings",
    "Deep Architecture Analysis & Comparative Overview",
    "Implementation Challenges & Practical Solutions",
    "Strategic Conclusion & Future Outlook",
)


FILLER = re.compile(
    r"(?i)\b(?:identifying|identify|addressing|understanding)\s+(?:\w+\s+){0,6}gaps?\b"
    r"[^.!?\n]{0,100}\b(?:further|more|additional)\s+(?:research|investigation|study|studies)\b"
)


_YEAR = r"(?:19|20)\d{2}"
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
          r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_PERIOD = re.compile(
    rf"\b\d{{1,2}}[/-]\d{{1,2}}[/-]{_YEAR}\b|"
    rf"\b(?:FY\s*)?{_YEAR}(?:\s*[-/\u2013]\s*(?:{_YEAR}|\d{{1,2}})(?:[-/]\d{{1,2}})?)?\b|"
    rf"\b(?:\d{{1,2}}\s+)?{_MONTH}\b(?:\s+\d{{1,2}}\b)?|\bQ[1-4]\b", re.I)
_VALUE = r"[+\-\u2212]?(?:\d+(?:\.\d+)?|\.\d+)"


_SAMPLE_ONLY = re.compile(
    r"(?i)\b(?:n\s*[:=]\s*\d[\d,]*|sample size(?: of)?\s*[:=]?\s*\d[\d,]*|"
    r"\d[\d,]*\s+(?:individuals?|participants?|respondents?|patients?|cases?|case[ -]?(?:notes?|reports?|files?)|"
    r"students?|teachers?|workers?|subjects?|samples?|charts?|datasets?|adults?|households?|"
    r"employees?|people|persons?|learners?|interviews?|"
    r"records?|surveys?|observations?|responses?|volunteers?))\b")
_RESPONSE_ONLY = re.compile(
    r"(?i)\b(?:(?:survey\s+)?response[ -]rate(?:\s+(?:was|of|at)|\s*[:=])?\s*\d+(?:\.\d+)?\s*%|"
    r"\d+(?:\.\d+)?\s*%\s*(?:(?:survey\s+)?response(?: rate)?|responded|returned the survey|survey participation))")


def outcome_issue(cell: str) -> str | None:
    cell = NUMERIC_CITATION.sub("", cell).strip()
    remaining, periods = _PERIOD.subn(" ", cell)
    if periods and re.fullmatch(r"(?:[\W_]|between|from|to|and|through|in|ended|ending|FY)*", remaining, re.I):
        return "contains only a date/period"
    # Remove study-design numbers before testing for a substantive result.
    cell, responses = _RESPONSE_ONLY.subn(" ", remaining)
    cell, samples = _SAMPLE_ONLY.subn(" ", cell)
    if responses or samples:
        cell = re.sub(r"(?i)\b\d[\d,]*\s+(?:sites?|groups?|schools?|countries|institutions?|centers?)\b", "", cell)
        if not re.search(
                r"(?i)\d|\b(?:higher|lower|improved|decreased|increased|reduced|unchanged|no difference|outperformed)\b", cell):
            return "reports only sample size or survey participation"
    if re.search(rf"\b(?:rate|index|score|ratio|coefficient|sensitivity|specificity|auc|accuracy)"
                 rf"\s*(?:of\s+|[:=]\s*)?{_VALUE}\b|\bfrom\s+{_VALUE}\s+to\s+{_VALUE}\b", cell, re.I):
        return None
    if re.search(r"(?i)\b\d+(?:\.\d+)?[KMBT]\b|\b(?:tens|hundreds|thousands) of (?:millions|billions)\b", cell):
        return None
    # Quantities can count devices, organizations or projects. Dates, sample
    # windows and locations alone do not establish an outcome.
    if re.search(r"(?i)\b\d[\d,.]*\+?\s+(?!to\b|in\b|at\b|of\b|and\b|sites?\b|locations?\b|"
                 r"months?\b|years?\b|districts?\b|states?\b|cities\b|weeks?\b)[a-z]{2,}\b", cell):
        return None
    if re.search(
        r"(?i)\d\s*%|\b(?:USD|INR|EUR|GBP)\s*\d|[$\u20b9]\s*\d|\d+(?:\.\d+)?\s*(?:ms|seconds?|hours?|days?|patients?|cases?|samples?|crores?|million|billion)\b|"
        r"\b(?:increased|decreased|better|worse|higher|lower|outperform(?:s|ed)?|improved|"
        r"reduced|unchanged|no difference|equivalent|comparable)\b|"
        r"\b(?:accuracy|sensitivity|specificity|auc|score|rate|cost|n)\s*[:=]?\s*\d|^\s*\d+(?:\.\d+)?\s*$",
        cell,
    ):
        return None
    return "missing a numeric metric, unit, or comparative result"


def missing_outcome(cell: str) -> bool:
    return outcome_issue(cell) is not None


def report_guardrail(output, source_count: int | None = None) -> tuple[bool, Any]:
    """Ask the writer to correct unsupported formatting before saving its draft."""
    text = normalize_percentages(output.raw.strip())
    sections = re.split(r"(?m)^## +(.+?)\s*$", text)
    headings = sections[1::2]
    issues = []
    count = prose_word_count(text)
    if not 950 <= count <= 1850:
        action = "trim" if count > 1850 else "add"
        sizes = [(heading, prose_word_count(section)) for heading, section in zip(headings, sections[2::2])
                 if heading.strip().casefold() != "references"]
        longest = max(sizes, key=lambda item: item[1]) if sizes else ("unsectioned body", count)
        issues.append(f"Found {count:,} prose words (allowed 950\u20131,850). To reach the 1,300-word target, "
                      f"{action} {abs(count - 1300):,} prose words. "
                      f"Longest section: {longest[0]} ({longest[1]:,} prose words).")
    if tuple(headings) != REPORT_SECTIONS or not text.startswith("# "):
        issues.append("Use the five requested ## headings and stop before References.")
    if source_count is not None:
        approved = set(range(1, source_count + 1))
        body = re.split(r"(?im)^#{2,3}\s+References\b", text, maxsplit=1)[0]
        cited = citation_ids(body)
        required = min(source_count, MIN_SOURCES)
        if len(cited) > MAX_SOURCES:
            issues.append(f"Cite at most {MAX_SOURCES} distinct approved sources.")
        if not source_count:
            issues.append("Approve at least one source before writing.")
        elif len(cited & approved) < required:
            issues.append(f"Cite at least {required} distinct approved sources with substantive evidence.")
        if cited - approved:
            issues.append(f"Remove unapproved citations {sorted(cited - approved)}.")
    malformed = re.search(r"\b\d+\.\d+,\d{3}\b", text)
    if malformed:
        issues.append(f"Check the mixed decimal and grouping separators in {malformed.group()}. "
                      "Copy the exact figure and scale from its source.")
    if FILLER.search(text):
        issues.append("Replace generic gap statements with a specific limitation and its implications.")
    for heading, section in zip(headings, sections[2::2]):
        if heading == REPORT_SECTIONS[2]:
            rows = [line.strip().strip("|").split("|") for line in section.splitlines()
                    if line.strip().startswith("|")]
            if len(rows) < 4 or rows[0][-1].strip().lower() != "source":
                issues.append("Include a comparison table with a final Source column and two or more data rows.")
            elif any(len(row) != len(rows[0]) or not citation_ids(row[-1]) for row in rows[2:]):
                issues.append("Cite the Source cell of each comparison row.")
            if rows:
                for col, label in enumerate(rows[0]):
                    if re.search(r"(?i)\b(?:metrics?|outcomes?|results?|endpoints?|findings?)\b", label):
                        for index, row in enumerate(rows[2:], start=1):
                            value = row[col].strip() if col < len(row) else ""
                            defect = outcome_issue(value)
                            if defect:
                                issues.append(f"Table data row {index}, {label.strip()} ({value[:80]!r}): "
                                              f"{defect}. Include the full quantitative comparison or measured outcome "
                                              "from the source, or omit this row.")
            before, _, _ = section.partition("|")
            if before.strip() and any(not citation_ids(p) for p in re.split(r"\n\s*\n", before.strip())):
                issues.append("Cite every paragraph preceding the table.")
            section = section.rsplit("|", 1)[-1]
        paragraphs = [p for p in re.split(r"\n\s*\n", section.strip()) if p.strip()]
        if heading == REPORT_SECTIONS[2] and len(paragraphs) not in (2, 3):
            issues.append("Write two or three analytical paragraphs below the comparison table.")
        if not paragraphs or any(not citation_ids(p) for p in paragraphs):
            issues.append(f"Add approved numeric citations to every prose paragraph in {heading}.")
    if issues:
        return False, "Correct the following defects and return the complete revised paper. " + " ".join(issues)
    return True, text


class ResearchCrewTasks:
    """Factory for configuring tasks and downstream context passing."""

    def __init__(self, config_dir: Path) -> None:
        self.config = load_yaml_config(config_dir / "tasks.yaml")
        self.report_config = load_yaml_config(config_dir / "report_writing.yaml")

    def planning_task(self, agent: Agent) -> Task:
        return Task(
            description=self.config["planning_task"]["description"],
            expected_output=self.config["planning_task"]["expected_output"],
            agent=agent,
        )

    def search_task(self, agent: Agent, planning_task: Task) -> Task:
        return Task(
            description=self.config["search_task"]["description"],
            expected_output=self.config["search_task"]["expected_output"],
            agent=agent,
            context=[planning_task],
        )

    def reading_task(self, agent: Agent, search_task: Task) -> Task:
        return Task(
            description=self.config["reading_task"]["description"],
            expected_output=self.config["reading_task"]["expected_output"],
            agent=agent,
            context=[search_task],
        )

    def critic_task(self, agent: Agent, search_task: Task, reading_task: Task) -> Task:
        return Task(
            description=self.config["critic_task"]["description"],
            expected_output=self.config["critic_task"]["expected_output"],
            agent=agent,
            context=[search_task, reading_task],
        )

    def writing_task(
        self,
        agent: Agent,
        planning_task: Task,
        critic_task: Task,
        output_file_path: str,
    ) -> Task:
        return Task(
            description=self.config["writing_task"]["description"],
            expected_output=self.config["writing_task"]["expected_output"],
            agent=agent,
            context=[planning_task, critic_task],
            output_file=output_file_path,
        )

    def report_writing_task(
        self,
        agent: Agent,
        output_file_path: str | None,
        source_count: int | None = None,
    ) -> Task:
        previous_rejection = None

        def validate_report(output) -> tuple[bool, Any]:
            nonlocal previous_rejection
            valid, feedback = report_guardrail(output, source_count)
            if not valid:
                draft = output.raw.strip()
                if draft == previous_rejection:
                    feedback = ("The last revision repeated the rejected draft verbatim. "
                                "Rewrite the affected paragraphs or rows and check each correction "
                                "before returning the full report. " + feedback)
                previous_rejection = draft
            return valid, feedback

        grounding = """
        Give priority to each study's own findings in [Primary Abstract | Year: YYYY].
        Attribute a result in Related Work or a blog to the original investigators by
        name ("citing <original authors>") and cite the approved document. Omit
        secondary statistics if their origin is unclear. Use one comparison row per
        underlying study or cohort even if multiple documents summarize the findings.
        Include publication year, sample size (N), population, site and follow-up
        whenever available in each citing paragraph and each table Scope and status
        cell. Identify the actual study period separately. Preserve the metric's
        denominator (e.g. per 1,000 LOC) and both baseline and treatment values.
        Report primary null or contrary findings alongside secondary gains and in the
        conclusion, including differences between phases. Never infer equivalence from
        nonsignificance. Never use instruction examples as source facts.
        Use "significantly" or "statistically significant" only if the cited excerpt
        explicitly reports significance (p < 0.05 or a source-reported non-overlapping
        confidence-interval comparison); otherwise describe the point estimates without
        significance language. Explicitly state any reported non-significant difference.
        Preserve exact multi-tier category labels: "some or high concern" does not
        mean "high risk of bias"; 13 some plus 4 high is not 17 high.
        Background disease or event prevalence is not a model's Measured outcome.
        Use evaluated performance metrics (sensitivity, specificity, AUC), or omit the row.
        Distinguish professional guidance ("recommends", "suggests") from a universal
        mandate ("requires", "mandates"); preserve the authority and applicability.
        Explicitly label stochastic optimization and simulation results as "modeled",
        "simulated", or "projected". Historical input measurements do not make model
        outputs "observed" results or an "empirical field deployment". Reserve those
        descriptions for documented measurements of actual field outcomes.
        """
        return Task(
            description=self.report_config["report_writing_task"]["description"]
                        .replace("{minimum_sources}", str(MIN_SOURCES))
                        .replace("{maximum_sources}", str(MAX_SOURCES)) + grounding + METHODOLOGY_RULES,
            expected_output=self.report_config["report_writing_task"]["expected_output"],
            agent=agent,
            guardrail=validate_report,
            guardrail_max_retries=2,
            output_file=output_file_path,
        )
