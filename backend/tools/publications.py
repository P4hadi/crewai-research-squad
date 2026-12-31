"""Identify the same publication across mirrors and publisher landing pages."""

import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from .bibliography import publication_year
from .search_tools import (MAX_SOURCES, MIN_SOURCES, blocked_url, rejected_pages,
                           off_domain_source, source_outcome_score)
from .search_tools import authority_rank, clean_snippet, clean_title, publication_ids, registrable_domain, weak_empirical_source


def normalized_title(title: str) -> str:
    return " ".join(re.findall(r"\w+", title.casefold().replace("_", " ")))


def same_title(a: str, b: str) -> bool:
    if a == b and len(a) >= 12 and a not in {"research article", "original article"}:
        return True
    if min(len(a), len(b)) < 24:
        return False
    return a[:41] == b[:41] or SequenceMatcher(None, a, b).ratio() >= 0.82


def relevance_penalty(source: dict, topic: str) -> int:
    """Prefer current, mode-matched evidence for contemporary research questions."""
    if not topic:
        return 0
    title = source.get("title") or ""
    history = re.search(r"(?i)\b(?:histor\w*|archival|pre[- ]?2000|(?:18|19)\d{2})\b", topic)
    year = publication_year({**source, **(source.get("citation_metadata") or {})})
    archival = bool(year and int(year) < 2000 and not history)
    heating = re.search(r"(?i)\b(?:heating|space heat|heat pumps?|decarboni[sz]\w*)\b", topic)
    cooling_only = (heating and not re.search(r"(?i)\bcooling\b", topic)
                    and re.search(r"(?i)\bcooling[- ](?:mode|only)\b", title))
    return int(archival) + int(bool(cooling_only))


def curate(candidates: list[dict], limit: int, topic: str = "") -> list[dict]:
    """Keep ranking order, replacing a mirror in place with a better edition."""
    selected = []
    for item in candidates:
        url = item["url"]
        host = urlsplit(url).hostname or ""
        if (authority_rank(url, item.get("title")) > 3 or blocked_url(url) or url in rejected_pages()
                or weak_empirical_source(item, topic)):
            continue
        snippet = item.get("snippet") or ""
        title = clean_title(item.get("title"), url, snippet)
        ids = publication_ids(url, snippet) | set(item.get("publication_ids", ()))
        key = normalized_title(title)
        if title == host or title == "Verified Source":
            key = ""
        preferred = host in {"pmc.ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov", "doi.org"}
        quality = (item.get("link_status") == "ok", bool(key), preferred, -authority_rank(url, title), len(key))
        source = dict(item, title=title, snippet=clean_snippet(snippet), publication_ids=ids)
        for index, (previous, name, rank) in enumerate(selected):
            if ids & previous["publication_ids"] or same_title(name, key):
                if quality > rank:
                    source["publication_ids"].update(previous["publication_ids"])
                    selected[index] = (source, key, quality)
                else:
                    previous["publication_ids"].update(ids)
                break
        else:
            selected.append((source, key, quality))

    def priority(item):
        return (item.get("link_status") != "ok", off_domain_source(item, topic),
                relevance_penalty(item, topic), -source_outcome_score(item, topic), authority_rank(item["url"], item["title"]))

    distinct = {}
    for source, _, _ in selected:
        domain = registrable_domain(source["url"])
        previous = distinct.get(domain)
        if previous is None or priority(source) < priority(previous):
            distinct[domain] = source
    ranked = list(distinct.values())
    # A failed probe cannot satisfy the healthy institutional minimum.
    strong = sorted((row for row in ranked if row.get("link_status", "ok") == "ok"
                     and authority_rank(row["url"], row.get("title")) <= 2
                     and not off_domain_source(row, topic)), key=priority)
    if len(strong) == 4 and all(row.get("link_status") == "ok" for row in strong):
        return strong[:min(limit, MAX_SOURCES)]
    # Reachable secondary sources beat transient mirrors when covering a shortfall.
    primary_urls = {row["url"] for row in strong}
    secondary = sorted((row for row in ranked if row["url"] not in primary_urls), key=priority)
    shortfall = max(0, MIN_SOURCES - len(strong))
    weak_count = 0
    capped = []
    for row in secondary:
        if authority_rank(row["url"], row.get("title")) == 3:
            if weak_count:
                continue
            weak_count += 1
        capped.append(row)
    secondary = capped
    return (strong + secondary[:shortfall])[:min(limit, MAX_SOURCES)]
