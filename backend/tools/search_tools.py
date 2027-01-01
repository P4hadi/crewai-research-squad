"""Tavily discovery and extraction with optional, bounded Apify enrichment."""

import asyncio
import ipaddress
import json
import socket
import os
import logging
import re

import aiohttp
import tldextract
from bs4 import BeautifulSoup

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event
from typing import Dict
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlsplit

from .bibliography import (
    arxiv_identifier, arxiv_metadata, citation_metadata, crossref_metadata, display_title,
    linked_metadata, source_doi, publication_year, crossref_title_metadata,
    pubmed_identifier, pubmed_summary_metadata, pdf_creation_date, is_presentation, presentation_metadata,
    academic_publisher, evidence_type, MARKET_DOMAINS, catalogue_metadata, summary_type,
)
from .sentences import split_sentences
from crewai.tools import tool
import requests
from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Default low-authority domain blocklist to keep reports strictly professional
LAST_RESORT_DOMAINS = {
    "currentaffairspulse.com", "superkalam.com", "lukmaanias.com", "drishtiias.com",
    "visionias.in", "insightsonindia.com", "byjus.com", "testbook.com", "substack.com",
}
DEFAULT_BLOCKED_DOMAINS = LAST_RESORT_DOMAINS | {
    "startupstash.com", "linkedin.com", "scribehow.com", "wifitalents.com", "absorb.md", "wikipedia.org", "wikihow.com",
    "instagram.com", "facebook.com", "tiktok.com", "pinterest.com",
    "quora.com", "x.com", "twitter.com", "reddit.com", "youtube.com",
    "medium.com", "blogspot.com", "wordpress.com", "swiftorial.com",
    "geeksforgeeks.org", "tutorialspoint.com"
} | MARKET_DOMAINS | {"intelligentliving.co"}

INSTITUTIONAL_DOMAINS = {
    "iea.org", "irena.org", "who.int", "rand.org", "nrel.gov", "eia.gov", "energy.gov",
    "pewresearch.org", "arxiv.org", "nature.com", "science.org", "ieee.org", "acm.org", "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov", "ac.uk", "gov", "gov.in", "pib.gov.in", "nic.in", "gov.uk", "gov.au", "edu", "ac.in", "europa.eu", "isas.nus.edu.sg", "worldbank.org",
    "imf.org", "oecd.org", "unesco.org", "brookings.edu", "nasscom.in",
}
RESEARCH_DOMAINS = {
    "sciencedirect.com", "weforum.org",
    "mckinsey.com", "springer.com",
}


def matches_domain(host: str, domains: set[str]) -> bool:
    host = host.casefold().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)



# Use the library's bundled Public Suffix List; never fetch or cache it at runtime.
_SUFFIXES = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)
BACKFILL_DOMAINS = (
    "iea.org", "irena.org", "oecd.org", "worldbank.org", "imf.org", "who.int",
    "nrel.gov", "eia.gov", "energy.gov", "pewresearch.org", "rand.org", "brookings.edu",
    "nature.com", "sciencedirect.com", "springer.com", "ieee.org", "arxiv.org",
    "pmc.ncbi.nlm.nih.gov",
    "pubmed.ncbi.nlm.nih.gov", "doi.org", "onlinelibrary.wiley.com", "tandfonline.com",
    "rsc.org", "iopscience.iop.org", "stanford.edu", "mit.edu", "cam.ac.uk", "ox.ac.uk",
)


def registrable_domain(url: str) -> str:
    host = (urlsplit(url).hostname or "").casefold().rstrip(".")
    parsed = _SUFFIXES(host)
    return parsed.domain + "." + parsed.suffix if parsed.domain and parsed.suffix else host


def weak_empirical_source(source: dict, topic: str = "") -> bool:
    """Coding examples are useful for coding tasks, not independent empirical evidence."""
    if re.search(r"(?i)market\s+size\s*[,/&-]?\s*share\s*(?:&|and)?\s*(?:forecast|report)", source.get("title") or ""):
        return True
    if blocked_url(source["url"]):
        return True
    context = topic or source.get("query") or ""
    if re.search(r"(?i)\b(?:python|programming|coding|software|code generation|source code|compiler|developer tooling|APIs?)\b", context):
        return False
    host = (urlsplit(source["url"]).hostname or "").casefold().rstrip(".")
    if matches_domain(host, {"johal.in", "patsnap.com"}) or host.startswith("eureka."):
        return True
    return bool(re.search(r"(?i)\bprint\s*\(|\bdef\s+\w+\s*\(|\bimport\s+(?:pandas|numpy)\b",
                          source.get("snippet") or ""))


def blocked_url(url: str) -> bool:
    return matches_domain(urlsplit(url).hostname or "", DEFAULT_BLOCKED_DOMAINS)


def rejected_destination(requested: str, result: dict) -> bool:
    """Inspect provider-reported page URLs, not the API endpoint's response URL."""
    origin = urlsplit(requested)
    for item in (result, result.get("crawl"), result.get("metadata")):
        if not isinstance(item, dict):
            continue
        for field in ("loadedUrl", "finalUrl", "final_url", "canonicalUrl", "canonical_url", "url"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                dest = urlsplit(urljoin(requested, value))
            except ValueError:
                return True
            if matches_domain(dest.hostname or "", DEFAULT_BLOCKED_DOMAINS):
                return True
            path = dest.path.strip("/").casefold()
            if (origin.path.strip("/") or origin.query) and (origin.path.strip("/"), origin.query) != (
                    dest.path.strip("/"), dest.query):
                content_query = any(not (key.startswith("utm_") or key in {"ref", "fbclid", "gclid"})
                                    for key, _ in parse_qsl(dest.query))
                if (not path and not content_query) or re.fullmatch(
                    r"(?:[a-z]{2}/)?(?:home|index\.html?|pricing|login|signup|products?|"
                    r"platform|features|solutions|tools|ai-literature-review)(?:/[^/]+)?", path
                ):
                    return True
    return False


def authority_rank(url: str, title: str = "") -> int:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".")
    if host in {"doi.org", "dx.doi.org"} and source_doi({"url": url}):
        return 1
    if (matches_domain(host, {"mental-momentum.ai"})
            or (not matches_domain(host, INSTITUTIONAL_DOMAINS)
                and re.search(r"/[a-z]{2}-[a-z]{2}/[^?#]*(?:statistics|stats)\b", parsed.path, re.I))):
        return 4
    summary = summary_type(url, title)
    if summary:
        return 3 if summary == "coursework" else 2
    if host.endswith((".edu", ".ac.uk")) and re.search(r"/blogs?(?:/|$)", parsed.path, re.I):
        return 2
    if matches_domain(host, {"academia.edu", "researchgate.net", "thewrap.com", "variety.com",
                             "mashable.com", "businessinsider.com"}):
        return 3
    if (host.endswith(".edu") and re.search(r"(?:^|\.)(?:online|onlinedegrees|bootcamp)\.", host)
            or re.match(r"^\s*\d{2,}\+?\s+.{0,70}\bstatistics\b", title or "", re.I)):
        return 3
    if matches_domain(host, INSTITUTIONAL_DOMAINS):
        educational = re.search(r"/(?:discovering-geology|education|explainer|learn|basics)(?:/|$)|/what-is-", parsed.path, re.I)
        return 2 if is_presentation(url, title) or educational else 1
    if host == "axi.lims.ac.uk" and parsed.path.startswith("/paper/"):
        return 1
    if ("/article/" in parsed.path
            and matches_domain(host, {"springer.com", "sciencedirect.com", "cspub-ijcisim.org"})):
        return 1
    if matches_domain(host, RESEARCH_DOMAINS):
        return 2
    return 3


def authority_tier(url: str, title: str = "") -> str:
    return {1: "Tier 1: Institutional", 2: "Tier 2: Trade/Research",
            3: "Tier 3: Secondary", 4: "Tier 4: Summary/roundup"}[authority_rank(url, title)]


MIN_SOURCES = max(1, min(10, int(os.getenv("MIN_SOURCES", "5"))))
MAX_SOURCES = max(MIN_SOURCES, min(10, int(os.getenv("MAX_SOURCES", "10"))))
WRITER_SNIPPET_CHARS = 1700


_FOOTER = re.compile(
    r"(?i)\b(?:e-?)?ISSN\s*:?\s*\d{4}[- ]?\d{3}[\dX]\b|"
    r"\bAdv (?:Bioeng|Biotechnol) Biomed Sci Res\b"
    r"(?:,?\s*\d{4}(?:,\s*\d+\(\d+\),?\s*[\d-]+)?)?|"
    r"\bVolume\s+\w+\s*\|\s*(?:Special\s+)?Issue\s+\w+(?:\s*\|[^\n]*)?|"
    r"(?m:^\s*(?:page\s+)?\d{1,4}(?:\s+(?:of|/)\s+\d+)?\s*(?:\||$))"
)



def topic_pillars(topic: str) -> list[str]:
    if ":" not in topic:
        return []
    parts = [re.sub(r"^and\s+", "", part.strip(), flags=re.I).strip(" .")
             for part in re.split(r",|;|\s+and\s+", topic.split(":", 1)[1])]
    parts = list(dict.fromkeys(part for part in parts if len(part) >= 3))
    return parts[:4] if len(parts) >= 2 else []


_OUTCOME_TERMS = {
    "retention": r"\b(?:retention|turnover|departures?|resignations?|attrition|quits?|staff leaving|employees? leaving)\b",
    "cost": r"\b(?:costs?|prices?|capex|opex|lcoe|lcos)\b|\$\s*/\s*kwh",
    "productivity": r"\b(?:productivity|throughput|output|delivery|sales per employee)\b",
    "burnout": r"\b(?:burnout|emotional exhaustion)\b",
}
_COHORT = re.compile(r"(?i)\bN\s*=\s*[\d,]+|\b[\d,]+\s+(?:patients|participants|subjects|workers|employees|samples)\b")


def pillar_matches(pillar: str, text: str) -> bool:
    for concept, pattern in _OUTCOME_TERMS.items():
        if re.search(pattern, pillar, re.I):
            if concept == "retention" and re.search(
                    r"(?i)retention of (?:the )?(?:policy|model|schedule)|policy continuation", text):
                if not re.search(r"(?i)turnover|departures?|resignations?|attrition|quits?", text):
                    return False
            return bool(re.search(pattern, text, re.I))
    terms = {word.casefold().removesuffix("s") for word in re.findall(r"\w+", pillar)
             if len(word) > 2 and word.casefold() not in {"the", "and", "for", "with"}}
    words = {word.casefold().removesuffix("s") for word in re.findall(r"\w+", text)}
    return bool(terms) and len(terms & words) >= max(1, (len(terms) * 2 + 2) // 3)



def off_domain_source(source: dict, topic: str) -> bool:
    """Reject an explicit sector mismatch, not merely an unfamiliar hostname."""
    industrial = r"heavy industr|steel|cement|refiner|industrial (?:carbon|capture|manufactur)"
    if not re.search(industrial, topic, re.I):
        return False
    text = (source.get("title") or "") + " " + (source.get("snippet") or "")
    return bool(re.search(r"\b(?:aviation|airports?|aircraft)\b", text, re.I)
                and not re.search(industrial + r"|\b(?:kilns?|blast furnaces?|ammonia|gas processing)\b", text, re.I))


def pillar_outcome_supported(pillar: str, source: dict, topic: str = "") -> bool:
    if off_domain_source(source, topic):
        return False
    for sentence in split_sentences(source.get("snippet") or ""):
        if not _numeric_outcome(sentence):
            continue
        if re.search(r"captur.*(?:efficien|rate)|recovery", pillar, re.I):
            label = re.search(r"(?i)(?:captur(?:e|ed|ing)[ -](?:rate|efficien\w*|fraction)|CO2 recovery|CO\u2082 recovery|removal efficiency)", sentence)
            if label:
                result = re.search(r"\d+(?:\.\d+)?\s*(?:%|per\s*cent)", sentence[label.end():label.end()+100], re.I)
                if result:
                    bridge = sentence[label.end():label.end()+result.end()]
                    if not re.search(r"(?i)account|contribut|methane|purity|feedstock|impurit|SO2|emission share", bridge):
                        return True
            if re.search(r"(?i)captur(?:e[sd]?|ing)\s+(?:up to |about |over |at least )?\d+(?:\.\d+)?\s*(?:%|per\s*cent)", sentence):
                return True
            continue
        if re.search(r"\bcost\w*|price|LCO", pillar, re.I):
            if (re.search(r"(?i)cost|price|CAPEX|OPEX|LCO", sentence)
                    and re.search(r"[$\u20ac\u00a3\u20b9]\s*\d|\d[^.;]{0,30}(?:per |/)(?:ton|tonne|kWh|MWh)|\b(?:USD|EUR|INR)\s*\d", sentence, re.I)):
                return True
            continue
        if pillar_matches(pillar, sentence):
            return True
    return False


def source_outcome_score(source: dict, topic: str) -> int:
    return sum(pillar_outcome_supported(pillar, source, topic) for pillar in topic_pillars(topic))


def _numeric_outcome(text: str) -> bool:
    """A requested endpoint must carry a quantity, not just a date or citation ID."""
    if _COHORT.search(text):
        return True
    text = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", "", text)
    text = re.sub(r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", "", text)
    month = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    text = re.sub(rf"\b(?:\d{{1,2}}\s+{month}|{month}\s+\d{{1,2}}),?\s+(?:19|20)\d{{2}}\b",
                  "", text, flags=re.I)
    text = re.sub(r"\b(?:19|20)\d{2}\b(?!\s*%)", "", text)
    return bool(re.search(r"\d", text))


def _select_evidence(scored: list[tuple], topic: str, budget: int, *, methods: bool = False) -> list[tuple]:
    """Reserve requested numeric endpoints before filling with repeated high-scoring facts."""
    pillars = topic_pillars(topic) or ([topic] if topic else [])
    ranked = sorted(scored, key=lambda item: (
        -(item[0] + 60 * bool(_numeric_outcome(item[2]) and any(pillar_matches(p, item[2]) for p in pillars))),
        item[1]))
    selected, seen = [], set()
    remaining = budget

    def choose(item):
        nonlocal remaining
        _, index, sentence = item
        if sentence in seen or len(sentence) + 7 > remaining:
            return False
        seen.add(sentence)
        selected.append((index, sentence))
        remaining -= len(sentence) + 7
        return True

    for pillar in pillars:
        if any(pillar_matches(pillar, sentence) for _, sentence in selected):
            continue
        for item in ranked:
            if _numeric_outcome(item[2]) and pillar_matches(pillar, item[2]) and choose(item):
                break
    if methods and not any(_COHORT.search(sentence) for _, sentence in selected):
        for item in ranked:
            if _COHORT.search(item[2]) and choose(item):
                break
    for item in ranked:
        if item[0] >= 3:
            choose(item)
    return sorted(selected)

def _trim_primary_abstract(abstract: str, budget: int, topic: str = "") -> str:
    """Keep complete methods/results sentences, restoring their source order."""
    structured = re.sub(
        r"(?i)\b(Background|Objectives?|Methods?|Materials and Methods|Results?|Findings|Conclusions?)\s*:[ \t]*",
        r"\n\1: ", abstract)
    candidates = []
    section = ""
    for line in structured.splitlines():
        label = re.match(r"(?i)^(Background|Objectives?|Methods?|Materials and Methods|Results?|Findings|Conclusions?):", line)
        if label:
            section = label[1].lower()
        for sentence in split_sentences(line.strip()):
            score = 3
            if section.startswith(("result", "finding")):
                score += 30
            if section.startswith(("method", "materials")):
                score += 15
            if section.startswith("conclusion"):
                score += 5
            if re.search(r"(?i)\b(?:no significant|non-significant|not statistically significant|no clear evidence)\b", sentence):
                score += 45
            if re.search(r"(?i)\d.*(?:%|sensitivity|specificity|AUC)|(?:sensitivity|specificity|AUC|p\s*[<=])[^.]*\d", sentence):
                score += 45
            if re.search(r"(?i)\bN\s*=\s*[\d,]+|\b[\d,]+\s+(?:patients|participants|subjects|samples|adults|cases|images)\b", sentence):
                score += 35
            if re.search(r"(?i)\b(?:found|revealed|showed|results?|outcomes?)\b", sentence):
                score += 12
            candidates.append((score, len(candidates), sentence))
    selected = _select_evidence(candidates, topic, budget, methods=True)
    if not selected:
        # A pathological single run-on abstract cannot fit; preserve a whole clause
        # if possible, otherwise mark the word-boundary truncation explicitly.
        clauses = re.split(r";\s+", abstract)
        fitting = next((part for part in clauses if len(part) <= budget), None)
        return fitting if fitting else abstract[:budget - 6].rsplit(" ", 1)[0] + " [...]"
    selected.sort()
    result = ""
    previous = -1
    for index, sentence in selected:
        separator = (" [...] " if index > previous + 1 else " ") if result else ""
        result += separator + sentence
        previous = index
    return result


def _html_text(value: str) -> str:
    if not re.search(r"<(?:table|tr|td|th)\b", value, re.I):
        return value
    soup = BeautifulSoup(value, "html.parser")
    for row in reversed(soup.find_all("tr")):
        cells = row.find_all(["th", "td"], recursive=False)
        if cells:
            row.replace_with("\n" + " | ".join(" ".join(cell.stripped_strings) for cell in cells) + "\n")
    return re.sub(r"\n[ \t]*\n+", "\n", soup.get_text(" ", strip=False)).strip()


def grounded_excerpt(summary: str, snippet: str, year: str | None, topic: str = "") -> str:
    """Keep study results ahead of secondary mentions within one approved snapshot."""
    limit = WRITER_SNIPPET_CHARS
    snippet = clean_snippet(snippet)
    if not isinstance(summary, str) or not summary.strip():
        return extract_key_sentences(snippet, topic, max_chars=limit)
    summary = _html_text(summary)
    plain = BeautifulSoup(summary, "html.parser").get_text(" ", strip=True) if "<" in summary else summary
    abstract = clean_snippet(plain)
    if " | " not in abstract:
        abstract = " ".join(abstract.split())
    abstract = re.sub(r"(?i)^abstract\b[\s:.-]*", "", abstract)
    abstract = re.split(r"(?i)\b(?:related work|references)\s*:", abstract, maxsplit=1)[0].strip()
    if re.match(r"(?i)^(?:download\b|reference data\b|view (?:full|article)|sign in\b|subscribe\b|navigation\b)", abstract):
        abstract = ""
    if not abstract:
        return extract_key_sentences(snippet, topic, max_chars=limit)
    label = f"[Primary Abstract | Year: {year or 'unknown'}] "
    budget = limit - len(label)
    if len(abstract) > budget:
        abstract = _trim_primary_abstract(abstract, budget, topic)
    primary = label + abstract
    if snippet and snippet not in abstract and len(primary) + 45 < limit:
        primary += "\n[Search excerpt] " + snippet
    return primary[:limit].rstrip()


def clean_snippet(text: str) -> str:
    """Remove recurring PDF page furniture before selecting evidence."""
    text = _html_text(text or "")
    text = re.split(
        r"(?i)(?:^|\s)#{1,6}\s+[^\n]{1,200}(?=\s+\d{1,3}%\s*match\b)"
        r"|\b(?:recommended (?:papers|articles)|related (?:papers|articles)|similar papers|people also read|readers also viewed|you may also like)\b"
        r"|(?<!\d)\d{1,3}(?:\.\d+)?\s*%\s*match\b", text or "", maxsplit=1)[0]
    lines = []
    # Drop bibliography tails only at a heading or consecutive numbered references,
    # not ordinary result lists or bracketed clinical fractions.
    text = re.split(r"(?im)^\s*#{0,6}\s*(?:references|bibliography)\s*:?\s*$", text, maxsplit=1)[0]
    tail = re.search(r"(?m)^\s*(?:\[1\]|1[.)])\s+[^\n]+\n\s*(?:\[2\]|2[.)])\s+", text)
    if tail:
        candidate = text[tail.start():]
        if re.search(r"(?i)\b(?:doi|https?://|et al\.|journal|vol\.|pp\.)", candidate):
            text = text[:tail.start()]
    for line in text.splitlines():
        if " | " in line:
            lines.append(line.strip())
            continue
        line = re.sub(r"(?i)^\s*(?:page\s+)?\d{1,4}\s*[-|]\s+(?=[A-Za-z])", "", line)
        if re.match(r"(?i)^\s*(?:citation:|cite this article|how to cite|copyright\b)", line):
            continue
        line = _FOOTER.sub("", line).strip(" |")
        if line and not re.fullmatch(r"(?i)(?:original research|open access|press release(?: page)?)", line):
            lines.append(line)
    return "\n".join(lines)


def publication_ids(url: str, snippet: str) -> set[str]:
    excerpt = re.split(r"(?im)^\s*#*\s*(?:references|bibliography)\s*$", snippet, maxsplit=1)[0]
    text = unquote(url + "\n" + excerpt).lower()
    ids = set()
    for doi in re.findall(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", text):
        doi = doi.rstrip(".,;:")
        if doi.count(")") > doi.count("("):
            doi = doi[:-1]
        ids.add(doi)
    ids.update("pmc" + n for n in re.findall(r"\bpmc(?:id)?\s*:?\s*(?:pmc)?(\d+)\b", text))
    for match in re.findall(r"\b(?:pmid\s*:?\s*|pubmed\.ncbi\.nlm\.nih\.gov/|pubmed/)(\d+)\b", text):
        ids.add("pmid:" + match)
    return ids



def invalid_display_title(value: str) -> bool:
    value = value.strip()
    hostname = re.fullmatch(r"(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?/?", value, re.I)
    address = re.search(r"(?i)\b(?:the honorable|chairman|chairwoman|chairperson|office building)\b"
                        r"|\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b", value)
    spaced_banner = re.fullmatch(r"(?:[A-Za-z]\s+){8,}[A-Za-z]", value)
    footnote_fragment = re.search(r"\b[A-Za-z][A-Za-z-]*[.!?]\d{1,3}\b|\bThese data\s*$", value, re.I)
    return bool(hostname or address or spaced_banner or mixed_pdf_banner(value) or footnote_fragment)


def mixed_pdf_banner(value: str) -> bool:
    tokens = re.findall(r"[A-Za-z]+", value)
    return (len(tokens) >= 8 and sum(len(t) <= 2 for t in tokens) / len(tokens) >= 0.4
            and sum(len(t) == 1 for t in tokens) >= 5)


def clean_title(title: str, url: str, snippet: str = "") -> str:
    """Prefer descriptive metadata, then evidence headings, sentences and URL slugs."""

    generic = re.compile(
        r"(?i)^(?:client challenge|temporarily (?:offline|unavailable)|service temporarily unavailable|access denied|under maintenance|policy report|key (?:takeaways|points)|"
        r"(?:\w+ )?paper template|[a-z]{2,8}\s+\d+\s*\(\d+\)|.{1,90}\([a-z]{2,9}\)\s+\d+\s*\(\d+\)|"
        r"[a-z]{2,7}\d{2,}|(?:however|therefore|moreover|consequently|furthermore),.*|the ability of\b.*)$|"
        r"^(?:press release(?: page)?|press information bureau|verified source|"
        r"home(?:page)?|index|about|blog|login|sign in|register|search|documentation|"
        r"tutorial|overview|welcome|new|articles?|medium|site|pressreleasepage)(?:\b|$)"
    )
    filename = re.compile(r"(?i)\.(?:pdf|xml|docx?|html?|aspx?|xlsx?)$")
    title = re.split(r"\s+\u00b7\s+", " ".join((title or "").split()), maxsplit=1)[0]
    draft = re.compile(r"(?i)\b(?:(?:master|final)\s+draft\b|draft\s*-|untitled\b)")
    if draft.search(title):
        title = ""
    title = re.sub(r"^([^:|]+?)\s*(?::\s*\1\s*)+(?=\||:|$)", r"\1 ", title, flags=re.I).strip()
    clean = display_title(title)
    cleaned_metadata = clean != title
    title = clean
    noise = re.compile(
        r"(?i)[\u2022\u25cf]|\b(?:the (?:key |main )?contributions of this (?:research|study|paper)|"
        r"client challenge|out-lined|sys-tematically|creative commons|cc by|terms and conditions|all rights reserved|"
        r"ISSN|original research|press release|special issue|volume\s+\w+\s*\||"
        r"adv bioeng biomed sci res|review of international studies)\b|(?:\.{3,}|\u2026)(?:\s*[:|\-].*)?$"
    )

    def body_fragment(value: str) -> bool:
        # PDF text layers can retain multiple discretionary breaks in a single sentence.
        return bool(draft.search(value) or invalid_display_title(value) or generic.match(value.strip("#* ")) or noise.search(value) or re.search(
            r"\b(?:is|are|was|were|in|of|for|the|to|with|and|on|including|fostering|promoting|enabling|supporting|building|through|among)$",
            value.rstrip(" .,:;"), re.I) or len(re.findall(r"\b[a-z]{2,}-[a-z]{3,}\b", value)) >= 2
                    and re.search(r"\b(?:this (?:study|paper|research)|as follows|we (?:will|propose))\b", value, re.I))

    if (not body_fragment(title) and len(title) >= (5 if cleaned_metadata else 12) and not generic.match(title) and not filename.search(title)
            and not re.match(r"(?i)^(?:https?://|page \d+|vol(?:ume)?\.? \d+|[\w-]+\s*[:|]\s*issue \d+)", title)):
        return title

    def readable(value):
        value = re.sub(r"(?i)^\s*(?:RE|Subject)\s*:\s*", "", value)
        words = re.sub(r"[*#_]+", " ", value).split()
        return " ".join(words[:26]).rstrip(" ,:;.")

    lines = clean_snippet(snippet).splitlines()
    citation = re.search(r"(?i)\bcitation:\s*.{2,100}?\((?:19|20)\d{2}\)\.\s+(.+?)\.\s", " ".join((snippet or "").splitlines()[:5]))
    if citation and len(citation[1]) >= 12 and not body_fragment(citation[1]):
        return readable(citation[1])
    for line in sorted(lines, key=lambda line: not line.lstrip().startswith("#")):
        if re.match(r"(?i)^(?:abstract|introduction|keywords|policy report|key takeaways)\s*:?\s*$", line):
            continue
        if re.match(r"(?i)^(?:volume|vol\.|issue|page|pp\.)\s+\d", line):
            continue
        if re.match(r"(?i)^(?:doi\s*:|pmid\b|pmcid\b|corresponding author|received:|submitted:|copyright)", line):
            continue
        if filename.search(line.strip()) or line.strip().startswith(("http://", "https://")):
            continue
        if body_fragment(line) or generic.match(line.lstrip("#* ")):
            continue
        candidate = display_title(readable(re.split(r"(?<=[.!?])\s+", line.strip())[0]))
        if (len(candidate) >= 12 and not body_fragment(candidate) and not generic.match(candidate)
                and not filename.search(candidate) and re.match(r"[^\W\d_]", candidate)):
            return candidate

    parsed = urlsplit(url)
    filename_title = title if filename.search(title) and "://" not in title and not noise.search(title) else ""
    for part in [filename_title, *reversed(parsed.path.split("/"))]:
        slug = filename.sub("", unquote(part))
        if re.match(r"(?i)^(?:doi|pmc|pdf|download|uploads?|handle|files?|content|fulltext|open-access-articles)$", slug):
            continue
        slug = re.sub(r"(?i)(?:^|[-_])(?:pmc\d+|[a-z]{2,6}\d{5,}|\d{5,})(?=$|[-_])", " ", slug)
        words = re.sub(r"[-_]+", " ", slug).strip()
        if re.fullmatch(r"(?i)bills?\s+\d+[a-z0-9]+", words):
            words = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", words.lower())
        if (len(words) >= 5 and not body_fragment(slug) and not body_fragment(words)
                and not generic.match(words) and not words.isdigit()):
            return " ".join(w.upper() if w.lower() in {"ai", "gpu", "us"} else w.capitalize()
                            for w in words.split()[:26])
    return "Verified Source" if url else ""


def _without_recommendations(text: str) -> str:
    lines = []
    skip_level = 0
    for line in text.splitlines():
        heading = re.match(r"^\s*(#{1,6})\s+", line)
        if re.fullmatch(r"\s*(?:#{1,6}\s*)?(?:\*{1,2})?(?:related|similar)\s+papers"
                        r"\s*:?(?:\*{1,2})?\s*:?\s*", line, re.I):
            skip_level = len(heading[1]) if heading else 6
            continue
        if skip_level and heading and len(heading[1]) <= skip_level:
            skip_level = 0
        if not skip_level:
            lines.append(line)
    return "\n".join(lines)


def extract_key_sentences(text: str, query: str, max_chars: int = WRITER_SNIPPET_CHARS) -> str:
    """Rank measured outcomes ahead of setup details, then restore reading order."""
    if max_chars <= 0:
        return ""
    text = re.sub(r"<(h[1-6]|caption)\b[^>]*>(.*?)</\1>", lambda m: "\n" + ("#" * int(m[1][1]) if m[1].lower().startswith("h") else "#") + " " +
                  re.sub(r"<[^>]+>", "", m[2]).strip() + "\n", text or "", flags=re.I | re.S)
    text = clean_snippet(_without_recommendations(text))
    if len(text) <= max_chars:
        return text
    terms = {w.casefold() for w in re.findall(r"\w+", query) if len(w) > 2}
    sentences = []
    heading = ""
    for line in text.splitlines():
        if re.match(r"^(?:#{1,6} +|(?:Table|Figure) +\d+[.: -])", line, re.I):
            heading = line
            continue
        if " | " in line:
            if not re.search(r"\d", line) and not re.fullmatch(r"[ :|-]+", line):
                heading = line
            elif not re.fullmatch(r"[ :|-]+", line):
                sentences.append((heading, line))
            continue
        sentences.extend((heading, part) for part in split_sentences(line))
    scored = []
    for index, (heading, sentence) in enumerate(sentences):
        lower = sentence.casefold()
        score = min(9, 3 * sum(word in lower for word in terms))
        if re.search(r"\b(results?|conclusions?|findings?|outcomes?)\b", lower):
            score += 6
        if re.search(r"\b(sensitivity|specificity|ungrad\w*|accuracy|auc|precision|recall)\b", lower):
            score += 12
        if re.search(r"%|\bpercent(?:age)?\b|[$\u20b9]\s*\d|\b(?:crores?|usd|inr)\b", lower):
            score += 10
        if re.search(r"\bn\s*=\s*\d|\b[\d,]+\s+(?:patients|participants|subjects|samples|adults)\b", lower):
            score += 7
        if re.search(r"\b(?:ungradable|ungradability|unreadable|uninterpretable)\b", lower):
            score += 8
        if re.search(r"\d", sentence):
            score += 2
            if heading:
                sentence = f"{heading}: {sentence}"
        scored.append((score, index, sentence))

    kept = _select_evidence(scored, query, max_chars)
    if any(" | " in sentence for _, sentence in kept):
        return "\n".join(sentence for _, sentence in kept)
    return " ".join(sentence for _, sentence in kept) if kept else text[:max_chars]


# URLs/domains excluded by a Reload Sources action so re-runs return different sites
EXCLUDED_SEARCH_URLS = set()
EXCLUDED_SEARCH_DOMAINS = set()

# Registry for verified sources during the research phase
VERIFIED_SEARCH_SOURCES: Dict[str, Dict[str, str]] = {}
VERIFIED_SEARCH_URLS: set[str] = set()

def clear_verified_sources():
    global VERIFIED_SEARCH_SOURCES, VERIFIED_SEARCH_URLS
    VERIFIED_SEARCH_SOURCES.clear()
    VERIFIED_SEARCH_URLS.clear()


# Bound concurrent connections, redirects, total time per URL and bytes per page.
_PROBE_BYTES = 256 * 1024
_PDF_PROBE_BYTES = 5 * 1024 * 1024
_PROBE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ResearchAssistant/1.0)",
    "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.5",
}
_NOT_FOUND = re.compile(r"\b(?:sorry,?\s+we (?:cannot|can't) find that page|page (?:was )?not found|"
                        r"404\s*[:|-]?\s*not found|the requested page could not be found)\b", re.I)


class _UnsafeAddress(ValueError):
    """Do not send probes to internal services or link-local destinations."""


def _public_address(address: str) -> None:
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast:
        raise _UnsafeAddress()


class _PublicResolver(aiohttp.ThreadedResolver):
    async def resolve(self, host, port=0, family=socket.AF_INET):
        addresses = await super().resolve(host, port, family)
        for address in addresses:
            _public_address(address["host"])
        return addresses


_OUTAGE = re.compile(r"\b(?:temporarily (?:offline|unavailable)|under maintenance|"
                     r"(?:site|website|service) is currently unavailable|scheduled maintenance in progress)\b", re.I)
_CHALLENGE = re.compile(r"\b(?:just (?:a )?moment|enable javascript and cookies|access denied|"
                        r"client challenge|cookies must be enabled|enable cookies|checking your browser|verify (?:you are|you're) human|captcha)\b", re.I)


def interstitial_status(text: str) -> str | None:
    text = " ".join(text.split())
    if _OUTAGE.search(text):
        return "unreachable_transient"
    if _CHALLENGE.search(text):
        return "bot_blocked"
    return None


def _page_metadata(data: bytes) -> dict | None:
    """Inspect a bounded HTML prefix. Missing-page messages must be prominent."""
    soup = BeautifulSoup(data, "html.parser")
    structured = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            structured = linked_metadata(json.loads(script.string or ""))
        except (ValueError, RecursionError, TypeError, AttributeError):
            continue
        if structured:
            break
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    headings = [tag.get_text(" ", strip=True) for tag in soup.select("title,h1,h2")]
    text = " ".join(soup.get_text(" ", strip=True).split())
    if any(_NOT_FOUND.search(line[:350]) for line in [*headings, text]):
        return None

    # A notice can be the whole document or a banner. Avoid classifying research
    # about outages or access denials by incidental words in its abstract.
    for heading in headings:
        status = interstitial_status(heading)
        if status:
            return {"_status": status}
    if not soup.find("article") and not soup.find("meta", attrs={"name": "citation_title"}):
        status = interstitial_status(text[:350])
        if status:
            return {"_status": status}
    tags = {}
    for tag in soup.find_all("meta", content=True):
        key = str(tag.get("name") or tag.get("property") or "").lower()
        if key in ("description", "og:description") and tag["content"].strip():
            tags.setdefault("description", tag["content"])
        if key.startswith(("citation_", "dc.", "article:", "og:", "prism.")):
            tags.setdefault(key, []).append(tag["content"])
    # Fall back to the HTML title only if no structured title was supplied.
    if soup.title and not structured.get("title") and not tags.get("citation_title") and not tags.get("dc.title"):
        value = soup.title.get_text(" ", strip=True)
        if value and not re.search(r"(?i)just a moment|access denied|robot check|captcha|please wait|sign in", value):
            tags["dc.title"] = value
    result = {**structured, **citation_metadata(tags)}
    published = re.search(r"\bPublished\s+(?:on\s+)?(\d{1,2}\s+[A-Za-z]{3,9}\s+(?:19|20)\d{2})\b", text[:200000], re.I)
    government = {str(tag.get("name") or "").lower(): tag["content"]
                  for tag in soup.find_all("meta", content=True) if str(tag.get("name") or "").startswith("govuk:")}
    if published:
        result["publication_date"] = published[1]
        result["year_provenance"] = "explicit_document_date"
    elif not result.get("publication_date"):
        first = government.get("govuk:first-published-at")
        public = government.get("govuk:public-updated-at")
        # A later publishing-system migration is not the document's first release.
        if first and (not public or first[:10] <= public[:10]):
            result["publication_date"] = first
    if government.get("govuk:primary-publishing-organisation"):
        result.setdefault("institution", government["govuk:primary-publishing-organisation"])
        result.setdefault("type", "report")
    academic = (result.get("doi") or result.get("journal") or tags.get("citation_title")
                or tags.get("citation_author") or result.get("type") == "article")
    if not result.get("abstract"):
        section = soup.select_one("section.abstract, div.abstract, [role=doc-abstract], #Abs1-content")
        if section:
            result["abstract"] = _html_text(str(section)) if section.find("tr") else section.get_text(" ", strip=True)
        elif tags.get("description") and (academic or tags.get("citation_publication_date")):
            result["abstract"] = tags["description"]
    return result


def first_page_metadata(data: bytes) -> dict:
    """Read one bounded PDF page in memory. A partial or encrypted file can still be live."""
    from io import BytesIO
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTChar, LTTextContainer

    try:
        page = next(extract_pages(BytesIO(data), maxpages=1, caching=False))
        lines, sizes = [], []
        for box in page:
            if not isinstance(box, LTTextContainer):
                continue
            for line in box:
                if line.get_text().strip():
                    lines.append(line.get_text().strip())
                    sizes.append(max((c.size for c in line if isinstance(c, LTChar)), default=0)
                                 if isinstance(line, LTTextContainer) else 0)
    except Exception:
        # Do not log parser exceptions containing document text.
        return {}
    metadata = pdf_heading_metadata(lines, sizes)
    try:
        from pdfminer.pdfparser import PDFParser
        from pdfminer.pdfdocument import PDFDocument
        from pdfminer.utils import decode_text
        document = PDFDocument(PDFParser(BytesIO(data)))
        for info in document.info:
            raw = info.get("CreationDate")
            value = decode_text(raw) if isinstance(raw, bytes) else str(raw or "")
            created = pdf_creation_date(value)
            if created:
                metadata["pdf_creation_date"] = created
                break
    except Exception:
        pass  # PDF metadata failure must not erase a successfully read heading.
    return metadata


def pdf_heading_metadata(lines: list[str], sizes: list[float] | None = None) -> dict:
    """Skip cover labels and issue headers. Stop before body text and references."""
    match = re.search(r"(?ims)^\s*abstract\b[\s.:\u2014-]*(.+?)(?=\n\s*(?:key\s*words?|index terms|"
                      r"(?:1\.?|I\.?)?\s*introduction|related work|references)\b|\Z)", "\n".join(lines))
    tags = {"abstract": match[1].strip()} if match else {}
    months = "January February March April May June July August September October November December"
    for line in lines[:40]:
        compact = re.sub(r"\s+", "", line)
        date = re.search(r"(?i)(" + "|".join(months.split()) + r")((?:19|20)\d{2})\b", compact)
        if date and (re.search(r"(?i)issue\d", compact) or re.fullmatch(date[0], compact, re.I)):
            tags.update(publication_date=date[1].title() + " " + date[2], year_provenance="explicit_document_date")
    if any(mixed_pdf_banner(line) for line in lines[:40]):
        # Inspect display-sized headings even if the text layer puts Introduction first.
        candidates = sorted(range(min(40, len(lines))), key=lambda i: -(sizes[i] if sizes else 0))
        for i in candidates:
            line = lines[i].strip()
            if not 2 <= len(line.split()) <= 25 or re.match(r"(?i)^(?:abstract|introduction|references)\b", line):
                continue
            if not clean_title(line, ""):
                continue
            for j in range(i + 1, min(i + 4, len(lines))):
                if not sizes or not sizes[i] or not 0.9 <= sizes[j] / sizes[i] <= 1.1:
                    break
                if not clean_title(lines[j], "") or lines[j].endswith("."):
                    break
                line += " " + lines[j].strip()
            tags["title"] = clean_title(line, "")
            break
    subject = next((re.sub(r"(?i)^\s*(?:RE|Subject)\s*:\s*", "", line).strip()
                    for line in lines[:40] if re.match(r"(?i)^\s*(?:RE|Subject)\s*:", line)), None)
    if subject and not invalid_display_title(subject):
        tags["title"] = subject
    service = next((line.strip() for line in lines[:30]
                    if re.fullmatch(r"(?:[A-Z][A-Za-z]+[ ]+){1,6}(?:Research Service|Agency)", line.strip())), None)
    if service:
        tags["institution"] = service
    # PDF line breaks delimit author lists and departments. Preserve a
    # state name only in a formal agency label with an explicit acronym.
    for line in lines[:60]:
        line = line.strip()
        agency = re.search(r"\b((?:[A-Z][a-z]+ ){1,3}Department of [A-Z][A-Za-z &-]+?)"
                           r"(?= \([A-Z]{2,10}\))", line)
        if agency:
            tags["institution"] = agency[1].removeprefix("The ")
            break
        affiliation = re.search(r"\b((?:University|Institute|Department) of [A-Z][A-Za-z &'-]+)"
                                r"(?=[.,(;]|$)", line)
        if affiliation:
            if not tags.get("institution") or tags["institution"].startswith("Department of "):
                tags["institution"] = affiliation[1].strip()
            if not affiliation[1].startswith("Department"):
                break

    dangling = re.compile(r"(?i)\b(?:is|are|was|were|of|in|for|to|with|and|the|on)$|:$")
    for index, line in enumerate(lines[:40]):
        line = display_title(line.strip())
        if re.match(r"(?i)^(?:abstract|introduction|references)\b", line):
            break
        if re.match(r"(?i)^(?:doi:|https?://doi.org/)", line):
            tags["doi"] = line
            continue
        if re.match(r"(?i)^(?:issn|volume|copyright|\u00a9|arxiv:|journal of|page \d|https?://)", line):
            continue
        label = re.match(r"(?i)^(authors?|written by|by|published(?: online)?|updated|institution|publisher)[: ]+\s*(.+)", line)
        if label:
            field = label[1].lower()
            if field.startswith("published") or field == "updated":
                tags["publication_date"] = label[2]
                tags["year_provenance"] = "explicit_document_date"
            elif field in {"institution", "publisher"}:
                tags[field] = label[2]
            else:
                tags.setdefault("authors", []).append(label[2])
            continue
        if re.search(r"(?i)\b(?:vol\.?|issue)\s*\d+|(?:19|20)\d{2}\s*$", line) and re.search(
                r"(?i)\b(?:journal|proceedings|vol\.?|issue)\b", line):
            continue
        if "title" in tags or not line or line.endswith("."):
            continue
        if not clean_title(line, "") and not dangling.search(line):
            continue
        # Join adjacent display lines only. Without font data require a dangling first line.
        for j in range(index + 1, min(index + 4, len(lines))):
            continuation = lines[j].strip()
            if not continuation or re.match(
                    r"(?i)^(?:abstract|keywords?|authors?|by|published|doi|issn|journal of|volume|https?|introduction)\b",
                    continuation) or continuation.endswith("."):
                break
            if sizes and sizes[index]:
                if not 0.9 <= sizes[j] / sizes[index] <= 1.1:
                    break
            elif not dangling.search(line):
                break
            line += " " + continuation
        if len(line.split()) >= 2:
            heading = clean_title(line, "")
            if heading:
                tags["title"] = heading
    if tags.get("title") and re.search(r"(?i)\breport\b", tags["title"]):
        years = set(re.findall(r"\b(?:19|20)\d{2}\b", tags["title"]))
        if len(years) == 1:
            tags.update(document_year=years.pop(), year_provenance="document_title")
    tags = {**presentation_metadata(lines), **tags}
    return citation_metadata({**tags, "citation_title": tags.get("title")})


async def _lookup(session, doi: str | None, arxiv: str | None) -> dict:
    """Query only fixed registry endpoints. Never forward search terms or excerpts."""
    if doi:
        url = "https://api.crossref.org/works/" + quote(doi, safe="/")
    elif arxiv:
        url = "https://export.arxiv.org/api/query?id_list=" + quote(arxiv)
    else:
        return {}
    try:
        async with session.request("GET", url, allow_redirects=False,
                                   headers={"Accept": "application/json, application/atom+xml"}) as response:
            if response.status != 200:
                return {}
            limit = 256 * 1024
            try:
                await response.content.readexactly(limit)
                return {}
            except asyncio.IncompleteReadError as exc:
                data = exc.partial
            if doi:
                return crossref_metadata(json.loads(data), doi)
            return arxiv_metadata(data, arxiv)
    except (aiohttp.ClientError, OSError, ValueError, TypeError, KeyError, AttributeError,
            IndexError, RecursionError):
        return {}


async def _lookup_pubmed(session, pmid: str) -> dict:
    """Query a fixed NCBI endpoint with only the validated publication identifier."""
    if not re.fullmatch(r"[1-9]\d{0,9}", pmid):
        return {}
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id=" + pmid + "&retmode=json"
    try:
        async with session.request("GET", url, allow_redirects=False,
                                   headers={"Accept": "application/json"}) as response:
            if response.status != 200:
                return {}
            try:
                await response.content.readexactly(256 * 1024)
                return {}
            except asyncio.IncompleteReadError as exc:
                return pubmed_summary_metadata(json.loads(exc.partial), pmid)
    except (aiohttp.ClientError, OSError, ValueError, TypeError, KeyError, AttributeError,
            IndexError, RecursionError):
        return {}


async def _lookup_title(session, title: str) -> dict:
    """Retry one transient Crossref title failure. Keep diagnostics free of query text."""
    url = "https://api.crossref.org/works?rows=3&query.title=" + quote(title[:300], safe="")
    headers = {"Accept": "application/json", "User-Agent": "AcademicResearchCrew/1.0 (Crossref metadata lookup)"}
    contact = os.getenv("CROSSREF_MAILTO", "").strip()
    if re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+", contact):
        headers["User-Agent"] += f" (mailto:{contact})"
        headers["mailto"] = contact
    for attempt in range(2):
        try:
            async with session.request("GET", url, allow_redirects=False, headers=headers, timeout=5) as response:
                if response.status != 200:
                    reason = f"http_{response.status}"
                    if response.status < 500:
                        break
                else:
                    try:
                        await response.content.readexactly(256 * 1024)
                        reason = "response_too_large"
                    except asyncio.IncompleteReadError as exc:
                        match = crossref_title_metadata(json.loads(exc.partial), title)
                        if match:
                            return match
                        reason = "no_title_match"
                    break
        except asyncio.TimeoutError:
            reason = "timeout"
        except (aiohttp.ClientError, OSError):
            reason = "transport_error"
            break
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
            reason = "invalid_response"
            break
        if attempt == 0:
            await asyncio.sleep(0.15)
    logger.info("Crossref title lookup failed (%s)", reason)
    return {}


def _dns_status(error: socket.gaierror) -> str:
    return "unreachable_transient" if error.errno == socket.EAI_AGAIN else "dead"


async def _probe(session, url: str) -> tuple[str, dict]:
    """Follow each redirect manually to apply the same address policy at every hop."""
    current = url
    method = "HEAD"
    path = urlsplit(url).path.lower()
    pdf = path.endswith(".pdf") or "/article/download/" in path
    try:
        for _ in range(7):
            parsed = urlsplit(current)
            host = parsed.hostname
            if (parsed.scheme not in {"http", "https"} or not host or parsed.username is not None
                    or parsed.port not in {None, 80, 443} or blocked_url(current)):
                return "dead", {}
            try:
                ipaddress.ip_address(host)
            except ValueError:
                pass  # DNS results are checked by the connector's resolver.
            else:
                _public_address(host)

            limit = _PDF_PROBE_BYTES if pdf else _PROBE_BYTES
            headers = {} if method == "HEAD" else {"Range": f"bytes=0-{limit - 1}"}
            async with session.request(method, current, allow_redirects=False, headers=headers) as response:
                status = response.status
                if status in {404, 410}:
                    return "dead", {}
                if status in {401, 403, 429}:
                    return "bot_blocked", {}
                if status in {301, 302, 303, 307, 308} and response.headers.get("Location"):
                    current = urljoin(current, response.headers["Location"])
                    continue
                if status >= 500 and status != 501:
                    return "unreachable_transient", {}
                if method == "HEAD":
                    # Even a successful HTML HEAD cannot rule out a soft 404.
                    if 200 <= status < 300 and response.content_type == "application/pdf":
                        pdf = True
                    method = "GET"
                    continue
                if not 200 <= status < 300:
                    return "unreachable_transient", {}
                if rejected_destination(url, {"url": current}):
                    return "dead", {}
                try:
                    data = await response.content.readexactly(limit)
                except asyncio.IncompleteReadError as exc:
                    data = exc.partial
                if data.startswith(b"%PDF-"):
                    return "ok", await asyncio.to_thread(first_page_metadata, data)
                metadata = _page_metadata(data[:_PROBE_BYTES])
                if metadata is None:
                    return "dead", {}
                state = metadata.pop("_status", "ok")
                return state, metadata
    except _UnsafeAddress:
        return "dead", {}
    except socket.gaierror as exc:
        return _dns_status(exc), {}
    except aiohttp.ClientConnectorError as exc:
        if isinstance(exc.os_error, socket.gaierror):
            return _dns_status(exc.os_error), {}
    except (aiohttp.ClientError, OSError, ValueError):
        pass
    return "unreachable_transient", {}


async def check_candidates(candidates: list[dict], audit: dict | None = None, *, topic: str = "") -> list[dict]:
    """Probe in parallel before the domain/DOI cap, preserving ranking order for refill."""
    if audit is not None:
        audit.update(checked=len(candidates), dropped_dead=0, backfilled=0, outage_skipped=0,
                     bot_blocked=0, unreachable_transient=0, ok=0)
    if not candidates:
        return []
    slots = asyncio.Semaphore(10)

    async def fetch_metadata(doi, arxiv):
        async with slots:
            try:
                return await asyncio.wait_for(_lookup(session, doi, arxiv), timeout=3)
            except asyncio.TimeoutError:
                return {}

    async def inspect(item):
        async with slots:
            try:
                status, tags = await asyncio.wait_for(_probe(session, item["url"]), timeout=4.5)
            except asyncio.TimeoutError:
                status, tags = "unreachable_transient", {}
        # OJS uses a stable article ID followed by file-specific download IDs.
        landing = re.sub(r"(/article/)download/(\d+)(?:/[^?#]*)?(?:[?#].*)?$", r"\1view/\2", item["url"])
        if landing != item["url"]:
            async with slots:
                try:
                    state, page = await asyncio.wait_for(_probe(session, landing), timeout=4.5)
                except asyncio.TimeoutError:
                    state = None
            if (state == "ok" and page.get("title")
                    and (page.get("doi") or page.get("author") or page.get("journal"))
                    and not (tags.get("doi") and page.get("doi") and tags["doi"] != page["doi"])):
                tags.update(page)
                if status != "ok":
                    item["url"] = landing
                    status = "ok"
        if audit is not None:
            audit["dropped_dead" if status == "dead" else status] += 1
        item["link_status"] = status
        if status == "dead":
            return None
        metadata = {**citation_metadata(item), **(item.get("citation_metadata") or {}), **tags}
        host = (urlsplit(item["url"]).hostname or "").lower()
        government = matches_domain(host, {"gov", "gov.uk", "gov.in", "gov.au"})
        if government:
            if not metadata.get("journal") and not metadata.get("doi"):
                for key, value in catalogue_metadata(item.get("snippet") or "").items():
                    if key == "publication_year" and publication_year(metadata):
                        continue
                    if not metadata.get(key):
                        metadata[key] = value
            if metadata.get("document_year"):
                metadata.update(publication_year=metadata["document_year"], year_provenance="document_title")
            elif metadata.get("pdf_creation_date") and not publication_year({**item, **metadata}):
                metadata.update(publication_year=metadata["pdf_creation_date"][:4], year_provenance="pdf_creation_date")
            if (metadata.get("institution") and not metadata.get("journal")
                    and metadata.get("type") not in {"article", "journal-article", "proceedings-article", "presentation"}):
                metadata["type"] = "report"
        pmid = pubmed_identifier(item)
        if pmid:
            async with slots:
                try:
                    entry = await asyncio.wait_for(_lookup_pubmed(session, pmid), timeout=3)
                except asyncio.TimeoutError:
                    entry = {}
            metadata.update({k: v for k, v in entry.items() if v})
        record = {**item, **metadata}
        record["snippet"] = clean_snippet(record.get("snippet"))
        doi = source_doi(record)
        if doi:
            metadata["doi"] = doi
        arxiv = arxiv_identifier(record)
        if arxiv:
            metadata["arxiv_id"] = arxiv
            if not all(metadata.get(k) for k in ("abstract", "author", "title", "publication_date", "venue")):
                entry = await fetch_metadata(None, arxiv)
                metadata.update({k: v for k, v in entry.items() if v})
        doi = metadata.get("doi")
        if doi and not doi.lower().startswith("10.48550/arxiv.") and (
                not metadata.get("abstract") or not metadata.get("publication_date")
                or not metadata.get("author") or not (metadata.get("venue") or metadata.get("journal"))):
            registered = await fetch_metadata(doi, None)
            metadata.update({k: v for k, v in registered.items() if v})
        title = clean_title(metadata.get("title") or item.get("title"), item["url"], record["snippet"])
        host = (urlsplit(item["url"]).hostname or "").lower()
        pdf = urlsplit(item["url"]).path.lower().endswith(".pdf")
        institutional = matches_domain(host, {"edu", "ac.uk", "gov", "gov.in", "edu.au"})
        publisher = academic_publisher(item["url"])
        if ((pdf and (institutional or len(title.split()) >= 5) or pmid or publisher)
                and len(title.split()) >= 3
                and (not publication_year({**record, **metadata}) or not metadata.get("doi")
                     or (publisher and not metadata.get("author")))):
            async with slots:
                try:
                    registered = await _lookup_title(session, title)
                except asyncio.TimeoutError:
                    registered = {}
            if registered and metadata.get("doi") and metadata["doi"].casefold() != registered.get("doi", "").casefold():
                registered = {}
            if not registered:
                if audit is not None:
                    audit["crossref_title_failures"] = audit.get("crossref_title_failures", 0) + 1
                item["metadata_diagnostics"] = {"crossref_title": "unavailable_or_unmatched"}
            else:
                metadata.update({k: v for k, v in registered.items() if v})
        summary = metadata.pop("abstract", "")
        year = publication_year({**record, **metadata})
        item["snippet"] = grounded_excerpt(summary, record["snippet"], year, topic or item.get("query") or "")
        if arxiv:
            item["publication_ids"] = set(item.get("publication_ids", ())) | {f"arxiv:{arxiv}"}
        suggested = metadata.pop("title", "")
        # Avoid replacing a good search headline with a broken PDF label or navigation text.
        title = clean_title(suggested, "") if suggested else ""
        if not title:
            title = clean_title(item.get("title"), item["url"], item.get("snippet"))
        item.update(title=title, citation_metadata=metadata)
        item["evidence_type"] = evidence_type(item)
        if metadata.get("doi"):
            item["publication_ids"] = set(item.get("publication_ids", ())) | {metadata["doi"].lower()}
        return item

    connector = aiohttp.TCPConnector(limit=10, limit_per_host=3, resolver=_PublicResolver())
    async with aiohttp.ClientSession(connector=connector, headers=_PROBE_HEADERS,
                                     cookie_jar=aiohttp.DummyCookieJar()) as session:
        checked = await asyncio.gather(*(inspect(item) for item in candidates))
    return [row for row in checked if row is not None]



_research_topic: ContextVar[str] = ContextVar("research_topic", default="")


@contextmanager
def research_topic(topic: str):
    """Keep the full research scope available to search tools across worker threads."""
    token = _research_topic.set(topic)
    try:
        yield
    finally:
        _research_topic.reset(token)


def search_tavily_results(query: str, *, last_resort: bool = False, include_domains: tuple[str, ...] | None = None, topic: str = "") -> list[dict[str, str]]:
    """Return structured results so ranking sees every URL before tool truncation."""
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return []

    url = "https://api.tavily.com/search"
    payload = {
        "api_key": api_key,
        "query": query,
        "search_depth": "advanced",
        "max_results": 10,
        "include_answer": False
    }
    if include_domains:
        payload["include_domains"] = list(include_domains)
    blocked = DEFAULT_BLOCKED_DOMAINS - LAST_RESORT_DOMAINS if last_resort else DEFAULT_BLOCKED_DOMAINS
    excluded_domains = blocked | EXCLUDED_SEARCH_DOMAINS
    if excluded_domains:
        payload["exclude_domains"] = sorted(excluded_domains)

    try:
        response = requests.post(url, json=payload, timeout=15)
        response.raise_for_status()
        data = response.json()
        items = data.get("results", []) if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
    except (requests.RequestException, ValueError):
        logger.warning("Tavily search failed. Skipping query.")
        return []

    results = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        source_url = (item.get("url") or "").strip().split("#")[0]
        try:
            parsed = urlsplit(source_url)
        except ValueError:
            continue
        domain = (parsed.hostname or "").rstrip(".").removeprefix("www.")
        if parsed.scheme not in ("https", "http") or not domain or source_url in EXCLUDED_SEARCH_URLS:
            continue
        if (matches_domain(domain, excluded_domains) or source_url in rejected_pages()
                or rejected_destination(source_url, item)):
            continue
        title = str(item.get("title") or "Verified Source").strip()
        content = str(item.get("content") or "")
        snippet = extract_key_sentences(content, topic or _research_topic.get() or query, max_chars=WRITER_SNIPPET_CHARS)
        VERIFIED_SEARCH_URLS.add(source_url)
        # Capture identifiers and headings before result scoring drops metadata.
        meta = {"title": clean_title(title, source_url, content), "snippet": snippet,
                "publication_ids": publication_ids(source_url, content),
                "published_date": item.get("published_date") or item.get("publication_date")}
        meta["citation_metadata"] = citation_metadata(item)
        VERIFIED_SEARCH_SOURCES[source_url] = meta
        search_pool()[source_url] = meta
        results.append({"url": source_url, "domain": domain, "query": query, **meta})
    return results


def execute_tavily_search(query: str) -> str:
    """Keep the CrewAI tool response compact while retaining complete metadata."""
    results = search_tavily_results(query)
    if not results:
        return "No Tavily results available for this query."
    blocks = [
        f"### Result {i}: {item['title']}\n- **URL:** {item['url']}\n- **Content:** {item['snippet']}\n"
        for i, item in enumerate(results, start=1)
    ]
    return "\n".join(blocks)[:2200]


@tool("Tavily AI Search")
def tavily_search(query: str) -> str:
    """Search the web for up-to-date facts, empirical benchmarks, and citations using Tavily AI."""
    return execute_tavily_search(query)


APIFY_TIMEOUT_SECONDS = 25
APIFY_MAX_URLS = 3
_session_sources: ContextVar[dict | None] = ContextVar("session_sources", default=None)
_crawl_urls: ContextVar[set | None] = ContextVar("crawl_urls", default=None)


_rejected_pages: ContextVar[set | None] = ContextVar("rejected_pages", default=None)


def rejected_pages():
    pages = _rejected_pages.get()
    return pages if pages is not None else set()


def search_pool():
    """Supplement a crew dossier only with results from its own searches."""
    pool = _session_sources.get()
    return pool if pool is not None else VERIFIED_SEARCH_SOURCES


# asyncio.to_thread copies the context. The shared event carries a 402 back
# to this investigation only, including calls made by the CrewAI reader.
_apify_blocked: ContextVar[Event | None] = ContextVar("apify_blocked", default=None)


@contextmanager
def apify_session():
    blocked = Event()
    token = _apify_blocked.set(blocked)
    pool_token = _session_sources.set({})
    reject_token = _rejected_pages.set(set())
    crawl_token = _crawl_urls.set(set())
    try:
        yield blocked
    finally:
        _rejected_pages.reset(reject_token)
        _crawl_urls.reset(crawl_token)
        _session_sources.reset(pool_token)
        _apify_blocked.reset(token)


def _apify_scrape(url: str) -> str:
    """Run one bounded crawl and read its dataset in the same HTTP request."""
    token = os.getenv("APIFY_API_TOKEN", "").strip()
    blocked = _apify_blocked.get()
    if not token or url not in VERIFIED_SEARCH_URLS or (blocked and blocked.is_set()):
        return ""

    crawled = _crawl_urls.get()
    if crawled is not None:
        if url in crawled or len(crawled) >= APIFY_MAX_URLS:
            return ""
        crawled.add(url)

    try:
        response = requests.post(
            "https://api.apify.com/v2/acts/apify~website-content-crawler/run-sync-get-dataset-items",
            headers={"Authorization": f"Bearer {token}"},
            params={"timeout": APIFY_TIMEOUT_SECONDS},
            json={
                "startUrls": [{"url": url}],
                "maxCrawlPages": 1,
                "maxCrawlDepth": 0,
                "saveMarkdown": True,
            },
            timeout=APIFY_TIMEOUT_SECONDS,
        )
        if response.status_code == 402:
            if blocked is not None:
                blocked.set()
            logger.warning("Apify HTTP 402 (quota or payment required). Skipping remaining crawls for this session and keeping Tavily snippets.")
            return ""
        response.raise_for_status()
        items = response.json()
        if not isinstance(items, list) or not items:
            return ""
        item = items[0]
        if not isinstance(item, dict):
            return ""
        if rejected_destination(url, item):
            rejected_pages().add(url)
            return ""
        content = item.get("markdown") or item.get("text")
        return _html_text(content.strip()) if isinstance(content, str) else ""
    except (requests.RequestException, ValueError):
        return ""


def enrich_snippet(url: str, query: str, original: str) -> str:
    """Distill only useful page content. A worker never mutates the registry."""
    if original.startswith("[Primary Abstract"):
        return original
    page = _apify_scrape(url)
    if not page or len(page) <= len(original):
        return original
    excerpt = extract_key_sentences(page, query, max_chars=WRITER_SNIPPET_CHARS)
    return excerpt[:WRITER_SNIPPET_CHARS] if excerpt else original


@tool("Tavily AI Scraper")
@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def tavily_scraper(url: str) -> str:
    """Extract clean, markdown-formatted text content from a URL using Tavily AI extraction API with Apify fallback."""
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return f"Error: TAVILY_API_KEY is missing. Cannot scrape {url}."

    # Tier 2: Attempt Tavily extraction first
    try:
        endpoint = "https://api.tavily.com/extract"
        payload = {
            "api_key": api_key,
            "urls": [url]
        }

        response = requests.post(endpoint, json=payload, timeout=15)
        if response.status_code != 200:
            logger.warning("[Hybrid Scraper] Tavily Extraction error: Status code %s. Triggering Apify fallback...", response.status_code)
        else:
            data = response.json()
            results = data.get("results", [])
            if results:
                if rejected_destination(url, results[0]):
                    rejected_pages().add(url)
                    return "Article redirected to an ineligible landing page. Skip this source."
                tavily_content = results[0].get("raw_content", "") or results[0].get("content", "")
                if tavily_content and len(tavily_content.strip()) >= 500:
                    logger.info("[Hybrid Scraper] Tavily extracted %d chars for %s.", len(tavily_content), url)
                    return _html_text(tavily_content)[:2500]
                else:
                    logger.info("[Hybrid Scraper] Tavily returned thin/empty content (%d chars) for %s. Triggering Apify fallback...", len(tavily_content) if tavily_content else 0, url)
            else:
                logger.info("[Hybrid Scraper] Tavily returned no results for %s. Triggering Apify fallback...", url)
    except (requests.RequestException, ValueError):
        logger.warning("Tavily extraction failed. Trying Apify.")

    # Tier 3: Apify fallback
    apify_content = _apify_scrape(url)
    if apify_content:
        return apify_content[:2500]

    if url in rejected_pages():
        return "Article redirected to an ineligible landing page. Skip this source."
    fallback = VERIFIED_SEARCH_SOURCES.get(url, {}).get("snippet")
    if fallback:
        return fallback
    return f"[ERROR] Extraction failed for {url} across both Tavily and Apify. Skip this URL or rely on other approved sources."

# Export unified tools for CrewAI agents
free_web_search = tavily_search
scrape_tool = tavily_scraper
