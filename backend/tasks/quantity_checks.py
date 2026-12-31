"""Offline checks for quantities in individually cited sentences and Markdown rows."""
from dataclasses import dataclass
from decimal import Decimal
import re

from backend.tools.sentences import split_sentences

_CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_CI_LEVEL = re.compile(r"\b(?:90|95|99)\s*%\s*(?:CI\b|confidence intervals?\b)", re.I)
_SCALE = {"thousand": 1000, "k": 1000, "lakh": 10**5, "million": 10**6,
          "m": 10**6, "crore": 10**7, "billion": 10**9, "b": 10**9,
          "trillion": 10**12, "t": 10**12, "lakh crore": 10**12}
_NUMBER = re.compile(
    r"(?<!\w)(?<!\d\.)(?:(?P<currency>\$|\u20b9|USD|INR|Rs\.?|rupees?)\s*)?"
    r"(?P<number>\d{1,2}\.\d{2},\d{3}|\d+(?:,\d{2,3})*(?:\.\d+)?)"
    r"(?:[ -]?(?P<scale>lakh crore|thousand|million|billion|trillion|lakh|crore|[kmbt])s?\b)?"
    r"(?:\s*\+?\s*(?P<unit>%|percent(?:age)?\b|per cent\b|GW|TWh|MW|GWh|"
    r"Wh\s*/\s*(?:kg|L)\b|kWh\s*/\s*kg\b|cycles?\b|"
    r"GPU[ -]?hours?\b|GPUs?\b|chips?\b|parameters?\b|rupees?\b|USD\b|INR\b))?", re.I)
_OPERATORS = {
    "no less than": ">=", "not less than": ">=", "no more than": "<=", "not greater than": "<=",
    "surpassed": ">", "over": ">", "exceeded": ">", "exceeds": ">", "exceeding": ">", "less than": "<", "below": "<", "up to": "<=", "at most": "<=",
    "greater than": ">", "more than": ">", "above": ">", "at least": ">=",
    "\u2264": "<=", "\u2265": ">=",
}
_BOUND = re.compile(r"(?:<=|>=|<|>|\u2264|\u2265|\b(?:" +
                    "|".join(re.escape(k) for k in _OPERATORS if k.isascii()) + r"))\s*$", re.I)
_FUTURE = re.compile(r"\b(?:expect\w*|forecast\w*|projected|projecting|targets?|targeted|targeting|"
                     r"planned|plans?|aims?|anticipated|estimated to|will|would|could|by end|proposed|proposes|scheduled)\b", re.I)
_REAL = re.compile(r"\b(?:completed|achieved|deployed|spent|delivered|installed|produced|assembled|"
                   r"tested|reached|reaching|realized|actual|recorded|observed|launched|achieves?|delivers?|supports?)\b", re.I)
_MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b(?=\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:19|20)\d{2})", re.I)


@dataclass(frozen=True)
class Measure:
    raw: str
    value: Decimal
    scale: int
    unit: str
    context: str
    position: int
    comparator: str = ""

    @property
    def total(self):
        return self.value * self.scale


def _measures(text):
    cleaned = _CITE.sub(lambda m: " " * len(m[0]), text)
    # The confidence level describes the interval, not a study endpoint.
    cleaned = _CI_LEVEL.sub(lambda m: " " * len(m[0]), cleaned)
    # Suppress day/month components as separate measurements, retaining the year.
    cleaned = _ISO.sub(lambda m: m["year"] + " " * (len(m[0]) - 4), cleaned)
    day_positions = {m.start(part) for m in _DAY.finditer(cleaned)
                     for part in ("before", "after") if m[part]}
    # Budget PDFs often specify the multiplier once in the table heading.
    table_header = re.search(r"(?i)\(\s*(?:amounts?\s+)?in\s*(?:\u20b9|\x60|rs\.?|inr|rupees?)?\s*"
                             r"(lakh crores?|crores?|lakhs?)\s*\)", cleaned)
    for match in _NUMBER.finditer(cleaned):
        if match.start() in day_positions:
            continue
        currency, digits, scale, unit = (s.lower() if s else "" for s in match.groups())
        if (table_header and match.start() >= table_header.end() and not scale and not unit
                and not re.fullmatch(r"(?:19|20)\d{2}", digits)
                and (currency or "." in digits or "," in digits or len(digits) > 3)):
            scale = table_header[1].lower()
            currency = currency or "inr"
        scale = scale.removesuffix("s")
        if re.fullmatch(r"\d{1,2}\.\d{2},\d{3}", digits):
            # Keep the entire malformed amount for the reviewer.
            yield Measure(match[0].strip(), Decimal(digits.replace(",", "").replace(".", "")), 1, "malformed", text, match.start())
            continue
        value = Decimal(digits.replace(",", ""))
        if currency or unit in {"usd", "inr", "rupee", "rupees"}:
            unit = "USD" if (currency or unit) in {"$", "usd"} else "INR"
        elif unit.startswith(("per", "%")):
            unit = "%"
        elif unit.startswith("gpu"):
            unit = "GPU-hours" if "hour" in unit else "GPUs"
        elif not scale and not unit and re.fullmatch(r"(19|20)\d{2}", digits):
            unit = "year"
        elif unit in ("chips", "parameters", "cycles"):
            unit = unit[:-1]
        unit = re.sub(r"\s+", "", unit)
        bound = _BOUND.search(cleaned[:match.start()])
        # "Over ten years" can describe the measurement window.
        if bound and bound[0].strip().lower() == "over" and re.match(
                r"\s+(?:years?|months?|weeks?|days?|decades?)\b", cleaned[match.end():], re.I):
            bound = None
        operator = bound[0].strip().casefold() if bound else ""
        start = bound.start() if bound else match.start()
        yield Measure(text[start:match.end()].strip(), value, _SCALE.get(scale, 1), unit, text,
                      start, _OPERATORS.get(operator, operator))


def _clause(q):
    # Do not transfer a later target to a measured value earlier in a sentence.
    before, after = q.context[:q.position], q.context[q.position:]
    boundary = r";| [\u2014\u2013] |,\s+(?:which|introducing)|\s+\|\s+|,\s+(?:with|while|alongside|but|though|accessible)|\band (?:introduced|announced|plans?|expects?)\b"
    boundary += r"|\b(?:and|but|while|whereas)\s+(?=(?:\w+\s+){0,2}(?:observed|reported|recorded|projected|forecast|expected|plans?|targets?)\b)"
    left = re.split(boundary, before, flags=re.I)[-1]
    # "from a target to the observed figure" describes a transition.
    left = re.sub(r"(?i)from .{0,45}\btargets? to ", "", left)
    left = re.split(r",\s*(?:and\s+)?(?=(?:the |a |an )?\w+ (?:was|were|is|are|listed|recorded|observed))", left, flags=re.I)[-1]
    return left + re.split(boundary, after, flags=re.I)[0]


def _status_issue(claim, source):
    if _FUTURE.search(claim) or re.search(
            r"\b(?:commitments?|projections?|unconfirmed|not|never|lacked formal confirmation)\b", claim, re.I):
        return False
    if re.search(r"\b(?:expect(?:ed|s)?|forecast\w*|project(?:ed|ions?)|planned|targets?|targeted|anticipated|aims?|by (?:19|20)\d{2})\b", source, re.I):
        return bool(_REAL.search(claim) or "|" in claim)
    return bool(
        re.search(r"\b(?:approved|sanctioned|allocated|budgeted|outlay)\b", source, re.I)
        and re.search(r"\b(?:spent|expenditure|disbursed|paid|spent on)\b", claim, re.I)
        or re.search(r"\b(?:listed|empanelled|empaneled|registered (?:units|devices|chips)|committed)\b", source, re.I)
        and re.search(r"\b(?:deployed|deployments|(?:became|are|were|now) operational|installed|activated)\b", claim, re.I)
    )


def _incompatible(a, b):
    if a.comparator.startswith(">") and b.comparator.startswith("<"):
        # Even when both endpoints include equality, reversing the bound
        # changes the reported guarantee and needs a source check.
        return a.total >= b.total
    if b.comparator.startswith(">") and a.comparator.startswith("<"):
        return _incompatible(b, a)
    return False


def _compare(q, candidates):
    # Compare the union of cited excerpts. Do not reject one citation just
    # because a different citation in the same sentence carries the number.
    if q.unit == "malformed":
        for pair in candidates:
            if pair[1].scale > 1 and pair[1].value == q.value:
                return "value", pair, "Mixed decimal and digit grouping separators"
        return None
    same = [(i, v) for i, v in candidates if v.total == q.total and
            (v.unit == q.unit or not q.unit or not v.unit)]
    if same:
        if q.unit == "%" and re.search(r"\d\.0+\s*(?:%|per\s*cent)", q.raw, re.I):
            percentages = [(i, v) for i, v in same if v.unit == "%" and v.scale == q.scale]
            if percentages and all(not re.search(r"\d\.\d", v.raw) for _, v in percentages):
                return "precision", percentages[0], "Added decimal precision absent in cited percentage"
        if not q.comparator and all(v.comparator for _, v in same):
            return "dropped_bound", same[0], "Exact value replaces a cited bound"
        if all(_incompatible(q, v) for _, v in same):
            return "comparator", same[0], "Opposite bounds on cited measurement"
        if q.unit == "year":
            return None
        listing = re.search(r"\b(?:listed|empanelled|empaneled|registered)\b", _clause(q), re.I)
        realized = re.search(r"\b(?:actual deployments?|actually deployed)\b", q.context, re.I)
        if listing and realized and not re.search(r"\b(?:not|unconfirmed|no)\b", q.context, re.I):
            return "status", same[0], "Listed inventory is not proof of deployment"
        if all(_status_issue(_clause(q), _clause(v)) for _, v in same):
            return "status", same[0], "Check forecast, approval or listing versus realized outcome"
        if not _FUTURE.search(q.context) and _REAL.search(q.context):
            for pair in same:
                if _target_column_value(q, pair[1].context):
                    return "status", pair, "A target-column metric is presented as achieved performance"
        return None
    if q.unit == "year":
        years = [pair for pair in candidates if pair[1].unit == "year"]
        if years:
            return "date", years[0], "Measurement year differs"
        return None
    for pair in candidates:
        v = pair[1]
        if v.value == q.value and q.scale != v.scale and (v.unit == q.unit or not v.unit or not q.unit):
            return "scale", pair, "Magnitude multiplier differs"
    for pair in candidates:
        v = pair[1]
        if v.total == q.total and v.unit and q.unit and v.unit != "year" and q.unit != v.unit:
            return "unit", pair, "Measurement unit differs"
    matching = [pair for pair in candidates if pair[1].unit == q.unit
                and (q.unit or pair[1].scale > 1 or q.scale == 1)]
    if matching and (q.unit or q.scale > 1 or len(matching) == 1):
        nearest = min(matching, key=lambda pair: abs(pair[1].total - q.total))
        return "value", nearest, "Value absent from cited measurements"
    if q.unit and not matching:
        explicit = [pair for pair in candidates if pair[1].unit and pair[1].unit != "year"]
        if len(explicit) == 1:
            return "unit", explicit[0], "No matching unit in cited measurements"
    return None


def _target_column_value(q, excerpt):
    """Carry a table header's target status only to its own values, not controls."""
    target_columns = set()
    targets, controls = [], []
    for line in re.split(r"\n|(?=#)", excerpt):
        cells = line.split("|")
        marked = {i for i, cell in enumerate(cells) if re.search(r"(?i)near[- ]term target|\btarget\b", cell)}
        if marked and not any(_NUMBER.search(cell) for cell in (cells[i] for i in marked)):
            target_columns = marked
            continue
        if not target_columns:
            continue
        for i, cell in enumerate(cells):
            (targets if i in target_columns else controls).extend(_measures(cell))
    def same(v):
        return v.total == q.total and (v.unit == q.unit or not v.unit or not q.unit)
    return any(same(v) for v in targets) and not any(same(v) for v in controls)


_ISO = re.compile(r"\b(?P<year>(?:19|20)\d{2})[-/](?P<month>0?[1-9]|1[0-2])[-/](?P<day>\d{1,2})\b")
_DAY = re.compile(
    r"\b(?:(?P<before>\d{1,2})(?:st|nd|rd|th)?\s+)?"
    r"(?P<month>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
    r"(?:\s+(?P<after>\d{1,2})(?:st|nd|rd|th)?)?,?\s+(?P<year>(?:19|20)\d{2})\b", re.I)


def _dates(text):
    for match in _ISO.finditer(text):
        month = "jan feb mar apr may jun jul aug sep oct nov dec".split()[int(match["month"]) - 1]
        yield (month, int(match["day"]), match["year"]), match[0]
    for match in _DAY.finditer(text):
        day = match["before"] or match["after"]
        if day:
            yield (match["month"].lower(), int(day), match["year"]), match[0]


_LABEL_NOISE = set("the and for with than more less greater above below least most percent up to "
                   "achieved reported measured about over under model system metric outcome source "
                   "quantitative empirical observed comparison technology platform device".split())


def _label_words(text):
    return set(re.findall(r"[a-z][a-z0-9-]+", text.casefold())) - _LABEL_NOISE


def _document_conflicts(rows, prose, evidence):
    for row, row_ids, header in rows:
        cells = row.context.strip().strip("|").split("|")
        col = row.context[:row.position].count("|") - 1
        metric = cells[col] + " " + (header[col] if 0 <= col < len(header) else "")
        entity = _label_words(cells[0])
        metric_words = _label_words(metric) - {"value", "result", "results", "performance"}
        for statement, ids in prose:
            shared = sorted(row_ids & ids)
            dropped = row.total == statement.total and bool(row.comparator) != bool(statement.comparator)
            if not shared or row.unit != statement.unit or not (dropped or _incompatible(row, statement)):
                continue
            words = _label_words(_clause(statement))
            if entity and not entity.issubset(words):
                continue
            if metric_words and not metric_words.intersection(words):
                continue
            if not (entity | metric_words).intersection(words):
                continue
            years = set(re.findall(r"\b(?:19|20)\d{2}\b", row.context))
            prose_years = set(re.findall(r"\b(?:19|20)\d{2}\b", statement.context))
            if years and prose_years and years.isdisjoint(prose_years):
                continue
            source = shared[0]
            # Target the prose instead when the cited evidence supports the table.
            cited = [(i, v) for i in shared for v in _measures(evidence[i]["excerpt"])
                     if v.unit == row.unit and v.total == row.total and v.comparator]
            target = statement if dropped and row.comparator else row
            if cited and all(_incompatible(statement, v) for _, v in cited):
                source, _ = cited[0]
                target = statement
            yield dict(sentence=target.context.strip(), cited_source=source,
                       evidence_excerpt=evidence[source]["excerpt"], check_type="document_comparator",
                       issue=f"Conflicting bounds for the same measurement: prose {statement.raw}, table {row.raw}.")
            break


def undated_population_stat(text: str) -> bool:
    """Only undated demographic headcounts, not outcomes or workforce advice."""
    if re.search(r"\b(?:19|20)\d{2}\b|historical|undated|year unspecified", text, re.I):
        return False
    return bool(re.search(
        r"\b\d[\d,.]*\s*(?:(?:thousand|million|billion|lakh|crore)s?\s+)?"
        r"(?:residents?|workers?|adults?|people|persons?|inhabitants?|employees?|"
        r"physicians?|doctors?|nurses?|professionals?|health workers?)\b", text, re.I))


def _conduct_year_supported(excerpt: str, year: str) -> bool:
    # Ignore publication labels. Require a collection/conduct cue in the same
    # clause, and a period that actually includes this year.
    cue = re.compile(r"\b(?:data (?:collection|were collected|was collected)|"
                     r"collected (?:data|between|from|in|during)|enroll(?:ed|ment)|"
                     r"recruit(?:ed|ment)|conducted|carried out|admissions?)\b", re.I)
    excerpt = re.sub(r"^\[Primary Abstract \| Year: \d{4}\]\s*", "", excerpt)
    for sentence in split_sentences(excerpt):
        for clause in re.split(r";|\b(?:but|whereas)\b", sentence):
            match = cue.search(clause)
            if not match:
                continue
            period = re.split(r"\b(?:published|released|accepted|submitted|publication)\b",
                              clause[match.end():], maxsplit=1, flags=re.I)[0]
            if re.search(r"\b" + year + r"\b", period):
                return True
            span = re.search(r"\b((?:19|20)\d{2})\s*(?:to|through|[-\u2013])\s*((?:19|20)\d{2})\b", period)
            if span and int(span[1]) <= int(year) <= int(span[2]):
                return True
    return False


_NUMBER_WORD = (r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
                r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
                r"sixty|seventy|eighty|ninety|hundred|thousand)")
_WRITTEN_STAT = re.compile(
    rf"\b{_NUMBER_WORD}(?:[ -]+{_NUMBER_WORD})*(?:\s+(?:per\s*cent|percentage points?)"
    rf"|\s+point\s+{_NUMBER_WORD}(?:[ -]+{_NUMBER_WORD})*)\b", re.I)
_OBSERVATIONAL = re.compile(
    r"\b(?:survey(?:s|ed|ing)?|viewpoints?|opinions?|perspectives?|conceptual|"
    r"cross[ -]sectional|observational|associations?|correlat\w*)\b", re.I)
_EXPERIMENT = re.compile(r"\b(?:RCTs?|randomi[sz]ed (?:controlled )?(?:trial|experiment|study)s?|"
                         r"causal identification)\b", re.I)
_PROOF = re.compile(r"\b(?:prov(?:e[sd]?|ing)|guarantees?|directly causes?|"
                    r"establish(?:es|ed)? causal(?:ity| effects?)|"
                    r"eliminat(?:e[sd]?|ing)\s+(?:(?:all|the|any|clinical|selection|measurement|statistical|remaining)\s+){0,3}"
                    r"(?:bias|risks?|errors?|burnout|fatigue|symptoms?|mortality|infections?))\b", re.I)


_SIMULATION = re.compile(r"\b(?:stochastic|simulations?|simulated|modeled potential|modelled potential)\b", re.I)
_FIELD_MEASUREMENTS = re.compile(
    r"\b(?:field measurements?|field trial|measured field outcomes?|observed field outcomes?|"
    r"field deployment data|measured on[- ]site|real[- ]world (?:trial|measurements?))\b", re.I)


def _observed_output(sentence: str) -> bool:
    for match in re.finditer(r"\b(?:observed|(?:empirical )?field deployment)\b", sentence, re.I):
        prefix = sentence[:match.start()]
        if re.search(r"\b(?:not|never|no|without|rather than|instead of|not an?|planned|proposed|future|simulated|modeled|modelled)\s+$", prefix, re.I):
            continue
        if match[0].lower() == "observed" and re.match(
                r"\s+(?:historical |input )?(?:weather|load|input|training|meteorological)\b",
                sentence[match.end():], re.I):
            continue
        return True
    return False


def _overclaim(sentence):
    for verb in _PROOF.finditer(sentence):
        if not re.search(r"(?i)\b(?:not|never|cannot|can't|doesn't|unable to|fails? to|insufficient to)"
                         r"(?:\s+\w+){0,2}\s*$", sentence[:verb.start()]):
            return True
    return False


def _outcome_key(label, outcome):
    """Key a suspected repeat by lead outcome, direction, magnitude and unit."""
    measurement = next((m for m in _measures(outcome) if m.unit != "year"), None)
    if not measurement:
        return None
    endpoint = re.split(r"[;|]|\b(?:and|alongside|with)\b", outcome.casefold())[0]
    metrics = {
        "tasks": r"\btasks?\b|\bthroughput\b|\bwork items?\b",
        "commits": r"\bcommits?\b",
        "duration": r"\b(?:duration|time|speed|latency)\b",
        "accuracy": r"\baccuracy\b",
        "retention": r"\bretention\b",
        "attrition": r"\b(?:attrition|resignations?|turnover)\b",
        "security": r"\bvulnerabilit(?:y|ies)\b",
    }
    for topic in (endpoint, label.casefold()):
        metric = next((name for name, pattern in metrics.items() if re.search(pattern, topic)), None)
        if metric:
            if metric == "tasks" and re.search(r"\b(?:duration|time|speed|latency|faster)\b", topic):
                metric = "duration"
            break
    if not metric:
        words = _label_words(label + " " + outcome[:measurement.position])
        metric = tuple(sorted(words - {"volume", "change", "gain", "increase", "reduction"}))
    if not metric:
        return None
    if re.search(r"(?i)\b(?:fewer|lower|declin\w*|fell|drop\w*|decreas\w*|reduc\w*)\b", endpoint):
        direction = "down"
    elif re.search(r"(?i)\b(?:greater|higher|more|increas\w*|rose|gain\w*|grew)\b", endpoint):
        direction = "up"
    else:
        direction = ""
    return (metric, measurement.total, measurement.unit, measurement.comparator), direction


def _year(source):
    for row in (source, source.get("citation_metadata") or {}):
        for field in ("year", "publication_year", "publication_date", "published_date"):
            year = re.match(r"^(?:19|20)\d{2}\b", str(row.get(field) or ""))
            if year:
                return year[0]
    marker = re.match(r"\[Primary Abstract \| Year: (\d{4})\]", source["excerpt"])
    return marker[1] if marker else None


def _study_flags(body, evidence, years):
    prior = {}
    body = re.split(r"(?im)^#{1,3}\s+References\b", body, maxsplit=1)[0]
    for block in re.split(r"\n\s*\n", body):
        prose = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith(("#", "|")))
        sentences = split_sentences(prose)
        paragraph_ids = {int(n) for group in _CITE.findall(prose) for n in group.split(",")}
        for i in sorted(paragraph_ids & years.keys()):
            if not re.search(r"\b" + years[i] + r"\b", prose):
                target = next(s for s in sentences if i in {int(n) for g in _CITE.findall(s) for n in g.split(",")})
                yield dict(sentence=target.strip(), cited_source=i, evidence_excerpt=evidence[i]["excerpt"],
                           issue=f"Include publication year {years[i]} for [{i}] in the paragraph.",
                           check_type="missing_publication_year")
        scope = metric = None
        for line in block.splitlines():
            table = line.lstrip().startswith("|")
            if not table:
                scope = metric = None
                if line.lstrip().startswith("#"):
                    continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if table else []
            if table and scope is None:
                scope = next((j for j, h in enumerate(cells) if re.search(r"(?i)\bscope\b", h)), -1)
                metric = next((j for j, h in enumerate(cells) if re.search(r"(?i)\b(?:outcomes?|metrics?|results?|findings?)\b", h)), 1)
                continue
            for sentence in ([line] if table else split_sentences(line)):
                ids = {int(n) for group in _CITE.findall(sentence) for n in group.split(",")} & evidence.keys()
                if not ids:
                    continue

                def finding(code, i, issue):
                    return dict(sentence=sentence.strip(), cited_source=i, evidence_excerpt=evidence[i]["excerpt"],
                                issue=issue, check_type=code)

                if table:
                    for i in sorted(ids & years.keys()):
                        if not re.search(r"\b" + years[i] + r"\b", line):
                            yield finding("missing_publication_year", i,
                                          f"Include publication year {years[i]} for [{i}] in the table row.")
                if table and metric < len(cells):
                    key = _outcome_key(cells[0], cells[metric])
                    if not key:
                        continue
                    signature, direction = key
                    history = prior.setdefault(signature, [])
                    for previous, trend in history:
                        if trend and direction and trend != direction:
                            continue
                        if previous.isdisjoint(ids):
                            yield finding("duplicate_table_outcome", min(ids),
                                          f"Check for the same study as {sorted(previous)}. If repeated, "
                                          "identify its authors and replace this row with a distinct primary endpoint.")
                            break
                    history.append((ids, direction))


_PERCENT_RANGE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:%|per\s*cent)?\s*(?:to|[-\u2013\u2014])\s*"
    r"(\d+(?:\.\d+)?)\s*(?:%|per\s*cent)(?![A-Za-z])", re.I)


def _percent_intervals(text):
    text = _CI_LEVEL.sub("", text)
    ranges = []
    for match in _PERCENT_RANGE.finditer(text):
        low, high = map(Decimal, match.groups())
        if 0 <= low <= high <= 100:
            ranges.append((low, high))
    return ranges


def _complement_supported(measure, excerpts):
    if measure.unit != "%" or not re.search(
            r"\b(?:remain(?:ing|der)?|residual|uncaptured|uncovered|not captured|rest)\b",
            measure.context, re.I):
        return False
    claim_ranges = _percent_intervals(measure.context)
    for excerpt in excerpts:
        ranges = _percent_intervals(excerpt)
        if claim_ranges:
            for low, high in ranges:
                expected = (100 - high, 100 - low)
                if expected in claim_ranges and measure.value in expected:
                    return True
        else:
            # Do not claim one exact complement of an uncertain source interval.
            masked = _PERCENT_RANGE.sub("", _CI_LEVEL.sub("", excerpt))
            for source in _measures(masked):
                if source.unit == "%" and not source.comparator and 0 <= source.total <= 100:
                    if measure.total == 100 - source.total:
                        return True
    return False


_INTERVAL = re.compile(
    r"(?<![\w.])(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(?:to|[-\u2013\u2014])\s*"
    r"(\d+(?:,\d{3})*(?:\.\d+)?))?\s*(Wh\s*/\s*(?:kg|L)|kWh\s*/\s*kg|GW|TWh|%|kWh)(?![A-Za-z])", re.I)


def _document_numeric_flags(body, evidence):
    """Compare explicit physical baselines, without guessing cell/pack equivalence."""
    records = []
    for line in re.split(r"(?im)^#{1,3}\s+References\b", body, maxsplit=1)[0].splitlines():
        if line.lstrip().startswith("#"):
            continue
        for sentence in ([line] if line.lstrip().startswith("|") else split_sentences(line)):
            ids = sorted({int(n) for group in _CITE.findall(sentence) for n in group.split(",")} & evidence.keys())
            if not ids:
                continue
            for match in _INTERVAL.finditer(sentence):
                low = Decimal(match[1].replace(",", "")); high = Decimal((match[2] or match[1]).replace(",", ""))
                prefix = re.split(r"[;|]", sentence[:match.start()])[-1][-140:]
                label = re.search(r"([A-Za-z][A-Za-z -]{1,40}):\s*$", prefix)
                baseline = bool(label or re.search(r"(?i)\b(?:baseline|control|comparator|conventional|traditional)\b", prefix))
                words = _label_words(label[1] if label else prefix) - set(
                    "energy density gravimetric volumetric cells cell batteries battery theoretical ceiling limit current actual commercial best".split())
                records.append(dict(sentence=sentence.strip(), ids=ids, low=low, high=high,
                                    unit=re.sub(r"\s+", "", match[3]).lower(), start=match.start(), end=match.end(),
                                    baseline=baseline, words=words))
    emitted = set()
    for row in records:
        sentence = row["sentence"]
        ratio = re.search(r"(?i)\b(double|twice|half)\b", sentence)
        if ratio and not re.search(r"(?i)\b(?:not|never|does not)\s+(?:roughly\s+)?$", sentence[:ratio.start()]):
            # The metric immediately preceding the ratio is the claimed result.
            preceding = [r for r in records if r["sentence"] == sentence and r["end"] <= ratio.start()]
            target = max(preceding, key=lambda r: r["end"]) if preceding else None
            if target is not row:
                continue
            baselines = [r for r in records if r is not row and r["unit"] == row["unit"]
                         and r["baseline"] and r["low"] > 0]
            local = [r for r in baselines if r["sentence"] == sentence]
            object_words = _label_words(sentence[ratio.end():])
            named = [r for r in baselines if r["words"] & object_words]
            candidates = local or named or baselines
            if candidates:
                base = candidates[0]
                lower, upper = row["low"] / base["high"], row["high"] / base["low"]
                expected = Decimal("0.5") if ratio[1].lower() == "half" else Decimal(2)
                tolerance = expected * (Decimal("0.15") if re.search(r"(?i)roughly|approximately|about", sentence) else Decimal("0.05"))
                if upper < expected - tolerance or lower > expected + tolerance:
                    key = (sentence, "document_ratio")
                    if key not in emitted:
                        emitted.add(key)
                        i = row["ids"][0]
                        yield dict(sentence=sentence, cited_source=i, evidence_excerpt=evidence[i]["excerpt"],
                                   check_type="document_ratio", issue=f"Explicit baseline implies {lower:.2f}-{upper:.2f}x, not {ratio[1]} ({expected}x). Reconcile the comparison.")
        if re.search(r"(?i)theoretical.{0,35}(?:ceiling|limit)|upper bound", sentence):
            for actual in records:
                if (actual["sentence"] == sentence or actual["unit"] != row["unit"]
                        or actual["high"] <= row["high"] or not (row["words"] & actual["words"])):
                    continue
                if _FUTURE.search(actual["sentence"]) or not re.search(
                        r"(?i)achiev|reach|top out|current|commercial|actual|contemporary", actual["sentence"]):
                    continue
                key = (sentence, "document_ceiling")
                if key not in emitted:
                    emitted.add(key); i = row["ids"][0]
                    yield dict(sentence=sentence, cited_source=i, evidence_excerpt=evidence[i]["excerpt"],
                               check_type="document_ceiling", issue=f"Reported actual {actual['high']} {row['unit']} exceeds asserted ceiling {row['high']}. Reconcile chemistry, scope and measurement level.")
                break


_SAMPLE_COUNT = re.compile(r"\bn\s*=\s*(\d{1,3}(?:,\d{3})+|\d+)(?!\w|[,.]\d)", re.I)
_SAMPLE_UNIT = r"(?:participants?|patients?|households?|studies|cases?|plots?|sites?|trials?|subjects?|respondents?)"


def _sample_supported(value: int, excerpt: str) -> bool:
    count = rf"(?<![\d,.])(?:{value}|{value:,})(?!\d|[,.]\d)"
    return bool(re.search(
        rf"(?i)(?:\bn\s*=\s*|\bsample size\s*(?:of|:|=)?\s*|"
        rf"\b{_SAMPLE_UNIT}\s*[:=]\s*){count}\b|{count}\s+(?:eligible |enrolled |participating )?{_SAMPLE_UNIT}\b",
        excerpt))


def quantity_flags(body: str, evidence: dict) -> list[dict]:
    """Flag possible discrepancies. No provider, filesystem or model dependencies."""
    # Publication dates label the citation, not the measurement period.
    marker = re.compile(r"^\[Primary Abstract \| Year: (?:\d{4}|unknown)\]\s*")
    passages = {i: [part for part in split_sentences(marker.sub("", row["excerpt"])) if part.strip()]
                for i, row in evidence.items()}
    numbers = {i: [v for part in parts for v in _measures(part)] for i, parts in passages.items()}
    years = {i: year for i, row in evidence.items() if (year := _year(row))}
    flags = list(_study_flags(body, evidence, years))
    rows, prose, header = [], [], []
    for line in body.splitlines():
        if re.match(r"^#{1,3}\s+References\b", line, re.I):
            break
        if line.startswith("#"):
            continue
        table = line.lstrip().startswith("|")
        if not table:
            header = []
        elif not header:
            header = line.strip().strip("|").split("|")
        sentences = [line] if table else split_sentences(line)
        for sentence in sentences:
            ids = sorted({int(n) for group in _CITE.findall(sentence) for n in group.split(",")} & evidence.keys())
            if not ids:
                continue
            candidates = [(i, v) for i in ids for v in numbers[i]]
            seen = set()

            def flag(kind, source, excerpt, issue):
                if (kind, source, issue) not in seen:
                    flags.append(dict(sentence=sentence.strip(), cited_source=source,
                                      evidence_excerpt=excerpt, issue=issue, check_type=kind))
                    seen.add((kind, source, issue))

            for sample in _SAMPLE_COUNT.finditer(sentence):
                value = int(sample[1].replace(",", ""))
                if value >= 1000 and not any(_sample_supported(value, evidence[i]["excerpt"]) for i in ids):
                    flag("unsupported_sample_size", ids[0], evidence[ids[0]]["excerpt"],
                         f"N={value:,} lacks an explicit sample denominator. Remove unsupported N and preserve the source unit.")
            for conduct in re.finditer(r"\bconducted\s+in\s+((?:19|20)\d{2})\b", sentence, re.I):
                for i in ids:
                    if conduct[1] == years.get(i) and not _conduct_year_supported(evidence[i]["excerpt"], conduct[1]):
                        flag("conduct_publication_year", i, evidence[i]["excerpt"],
                             "Publication year does not establish the study-conduct or data-collection year.")

            if re.search(r"(?i)\d(?:[\d,.]*\d)?\s+percent\b", sentence):
                flag("percentage_format", ids[0], evidence[ids[0]]["excerpt"],
                     "Use % after numeric percentages rather than the word percent.")
            if not table and _WRITTEN_STAT.search(sentence):
                flag("written_statistic", ids[0], evidence[ids[0]]["excerpt"],
                     "Write percentages and decimals as exact source numerals.")
            if _overclaim(sentence):
                for i in ids:
                    excerpt = evidence[i]["excerpt"]
                    if _OBSERVATIONAL.search(excerpt) and not _EXPERIMENT.search(excerpt):
                        flag("causal_overclaim", i, excerpt,
                             "Observational or conceptual evidence alone cannot establish causality.")

            if re.search(r"(?i)\b(?:statistically\s+)?significant(?:ly)?\b", sentence) and not re.search(
                    r"(?i)\b(?:not\s+(?:statistically\s+)?significant|no significant|non[- ]significant|"
                    r"without (?:a )?(?:statistically )?significant)\b", sentence):
                excerpts = [evidence[i]["excerpt"] for i in ids]
                negative = re.compile(r"(?i)\b(?:not statistically significant|no significant difference|non[- ]significant)\b")
                # Mixed endpoints need semantic review; do not transfer one endpoint's null result
                # onto another endpoint whose significance the source explicitly confirms.
                positive = re.compile(r"(?i)(?<!not )\bstatistically significant\b|\bp\s*<\s*0\.0[0-4]\d*")
                for i, excerpt in zip(ids, excerpts):
                    without_nulls = negative.sub("", excerpt)
                    if negative.search(excerpt) and not positive.search(without_nulls):
                        flag("significance_overclaim", i, excerpt,
                             "Draft claims significance but the cited excerpt explicitly reports a non-significant result.")

            if (_observed_output(sentence)
                    and not any(_FIELD_MEASUREMENTS.search(evidence[i]["excerpt"]) for i in ids)):
                for i in ids:
                    if _SIMULATION.search(evidence[i]["excerpt"]):
                        flag("modeled_as_observed", i, evidence[i]["excerpt"],
                             "Simulation or stochastic planning results are modeled potential, not observed field outcomes.")

            measures = list(_measures(sentence))
            forecasts = []
            for q in measures:
                if q.unit in {"USD", "INR"}:
                    tail = sentence[q.position + len(q.raw):]
                    deadline = re.match(r"\s*(?:annually|per year)?\s*(?:by|in)\s+((?:19|20)\d{2})", tail, re.I)
                    if deadline:
                        forecasts.append((q, int(deadline[1])))
            independent = re.search(r"\b(?:alternative|independent|competing) (?:model|forecast|scenario|estimate)", sentence, re.I)
            if not independent and re.search(r"\b(?:expansion|growth|rises?|rising|increase[sd]?)\b", sentence, re.I):
                for (first, year), (last, later) in zip(forecasts, forecasts[1:]):
                    if first.unit == last.unit and later > year and last.total < first.total:
                        flag("forecast_path", ids[0], evidence[ids[0]]["excerpt"],
                             f"Decline from {first.raw} in {year} to {last.raw} in {later} described as growth.")
            for q in measures:
                if q.unit != "year":
                    if table:
                        rows.append((q, set(ids), header))
                    else:
                        prose.append((q, set(ids)))
                if q.unit == "year" and any(str(q.value) == years.get(i) for i in ids):
                    continue
                if _complement_supported(q, [evidence[i]["excerpt"] for i in ids]):
                    for i in ids:
                        excerpt = evidence[i]["excerpt"]
                        if _complement_supported(q, [excerpt]) and _status_issue(_clause(q), excerpt):
                            flag("status", i, excerpt,
                                 "A derived complement retains the source's forecast or target status.")
                    continue
                problem = _compare(q, candidates)
                if problem:
                    kind, (i, v), reason = problem
                    flag(kind, i, v.context, f"{reason}: draft {q.raw}, excerpt {v.raw}.")
            # Also cover qualitative quantities such as "tens of millions".
            for phrase in re.findall(r"\b(?:tens|hundreds|thousands) of (?:millions|billions)\b", sentence, re.I):
                matches = [(i, part) for i in ids for part in passages[i] if phrase.lower() in part.lower()]
                if matches and all(_status_issue(sentence, part) for _, part in matches):
                    i, part = matches[0]
                    flag("status", i, part, f"Check forecast presented as observed output: {phrase}.")
            dates = [(i, key, raw) for i in ids for key, raw in _dates(evidence[i]["excerpt"])]
            for key, raw in _dates(sentence):
                related = [(i, date) for i, date, _ in dates if date[2] == key[2]]
                if related and not any(date == key for _, date in related):
                    i = related[0][0]
                    flag("date", i, evidence[i]["excerpt"], f"Check date {raw} against the cited dates.")
            months = {m.lower() for i in ids for m in _MONTH.findall(evidence[i]["excerpt"])}
            month_text = _DAY.sub(lambda m: "" if m["before"] or m["after"] else m[0], sentence)
            for month in _MONTH.findall(month_text):
                if months and month.lower() not in months:
                    i = next(i for i in ids if _MONTH.search(evidence[i]["excerpt"]))
                    flag("date", i, evidence[i]["excerpt"], f"Check month {month} against the cited dates.")
    flags.extend(_document_conflicts(rows, prose, evidence))
    flags.extend(_document_numeric_flags(body, evidence))
    return flags
