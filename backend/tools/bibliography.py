"""Citation metadata from approved records, publisher tags and identifiers."""

from datetime import date
import re
from difflib import SequenceMatcher
import unicodedata
from urllib.parse import unquote, urlsplit


_ACRONYMS = re.compile(r"\b(?:MBSE|ISEDJ|O\*NET|SIPRI|PIB|REFLECT|ICC|MoD|FY|AI|LLMs?|GDP|EU|US|UK|SAEM|MCP|NIST|COVID-19|TikTok|NHS|USA|ML|GPU)\b")

ACADEMIC_PUBLISHERS = {
    "ieeexplore.ieee.org", "sciencedirect.com", "springer.com", "onlinelibrary.wiley.com",
    "nature.com", "tandfonline.com", "dl.acm.org", "iopscience.iop.org", "rsc.org",
}
MARKET_DOMAINS = {"dataintelo.com", "grandviewresearch.com", "mordorintelligence.com",
                  "fortunebusinessinsights.com", "precedenceresearch.com"}
EVIDENCE_TYPES = {"peer_reviewed_article", "preprint", "institutional_report",
                  "industry_article", "market_report", "presentation", "university_news", "institutional_portal",
                  "coursework", "extension_summary"}


def academic_publisher(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in ACADEMIC_PUBLISHERS)


def summary_type(url: str, title: str = "") -> str | None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.endswith((".edu", ".ac.uk", ".edu.au")):
        path = unquote(parsed.path)
        if re.search(r"/(?:(?:courses?|students?)(?:/|$)|~)", path, re.I):
            return "coursework"
        if host.startswith("extension.") or ".extension." in host:
            return "extension_summary"
    if host.endswith((".edu", ".ac.uk")) and (
            re.search(r"/(?:news|bcnews|press|stories)(?:/|$)", parsed.path, re.I)
            or host.startswith(("news.", "press.", "stories."))):
        return "university_news"
    if host.endswith((".gov", ".gov.uk", ".gov.in")) and not parsed.path.lower().endswith(".pdf"):
        path = parsed.path.rstrip("/")
        if re.search(r"/(?:reports|publications|studies)/[^/]+$", path, re.I):
            return None
        hub_path = re.search(r"/(?:portal|overview|resources|studies|resource-library|reports)$", path, re.I)
        label = (title or "") + " " + path.split("/")[-1].replace("-", " ")
        hub_title = re.search(
            r"(?i)\b(?:resource (?:hub|library|directory)|collection of reports|research portal|"
            r"examples of end-use load profiles|residential building stock (?:decarbonization )?analysis)\b",
            label)
        if hub_path or hub_title:
            return "institutional_portal"
    return None


def evidence_type(source: dict) -> str:
    """Describe source provenance, not the strength of its measured findings."""
    meta = {**source, **(source.get("citation_metadata") or {})}
    host = (urlsplit(source.get("url") or "").hostname or "").lower()
    title = str(source.get("title") or "")
    summary = summary_type(source.get("url") or "", title)
    if summary:
        return summary
    if is_presentation(source.get("url") or "", title):
        return "presentation"
    if any(host == d or host.endswith("." + d) for d in MARKET_DOMAINS) or re.search(
            r"(?i)market (?:size|share)|forecast report", title):
        return "market_report"
    if arxiv_identifier(meta) or re.search(r"(?i)\bpreprint\b", str(meta.get("type") or "")):
        return "preprint"
    if re.search(r"/(?:news|media|blog|press|stories)(?:/|$)", urlsplit(source.get("url") or "").path, re.I):
        return "industry_article"
    if meta.get("journal") or academic_publisher(source.get("url") or ""):
        return "peer_reviewed_article"
    if (host.endswith((".gov", ".gov.uk", ".gov.in", ".edu", ".ac.uk"))
            or meta.get("institution") or str(meta.get("type") or "") in {"report", "techreport"}):
        return "institutional_report"
    return "industry_article"


def _case_word(match):
    word = match[0]
    if word == "MOD":
        return "MoD"
    if word == "TIKTOK":
        return "TikTok"
    if word == "LLMS":
        return "LLMs"
    return word if _ACRONYMS.fullmatch(word) else word.capitalize()


def display_title(title: str) -> str:
    title = re.sub(r"\s+-\s+(?:GOV\.UK|British Geological Survey)\s*$", "", title, flags=re.I)
    title = re.sub(r"^\s*\[(?:arxiv:\s*)?\d{4}\.\d{4,5}(?:v\d+)?\]\s*", "", title, flags=re.I)
    title = re.sub(r"^Journal of .{3,150}?\s+Volume\s+\d+,?\s+Issue\s+\d+,?\s+(?:19|20)\d{2}\s*[:,-]?\s*",
                   "", title, flags=re.I)
    pdf_badge = bool(re.match(r"(?i)^\s*\[pdf\]", title))
    title = re.sub(r"(?i)^\s*(?:\[pdf\]\s*|item\s+[-\u2013\u2014]\s+)", "", title)
    title = re.sub(r"(?i)\s*(?:[-\u2013\u2014]\s+(?:[^|]+?[-\u2013\u2014]\s+)?figshare|"
                   r"\|\s*(?:reuters institute(?: for the study of journalism)?|"
                   r"humanities and social sciences communications|sciencedirect|luminate|"
                   r"springer nature link|springerlink|nature|figshare))\s*$", "", title).strip()
    # Preserve the short agency credit in the existing PIB release format.
    title = re.split(r"(?i)\s*\|(?!\s*PIB\s*$)|\s+[\u2013\u2014]\s+|\s+:\s*[^:]*:\s*:"
                     r"|\s+-\s+(?:news\d+|[^|]+ (?:news|press|journal|university))\s*$", title, 1)[0].strip()
    title = re.sub(r"\s+\d\s+[-\u2013\u2014]\s+[A-Z][a-z]+ [A-Z][a-z]+$", "", title)
    if pdf_badge or title.isupper():
        title = re.sub(r"\s+\d{1,3}$", "", title).strip()
    if title.isupper():
        title = re.sub(r"O\*NET|[\w]+(?:-19)?", _case_word, title)
    return title


def source_doi(source: dict) -> str | None:
    url = urlsplit(source.get("url") or "")
    path = unquote(url.path)
    excerpt = re.split(r"(?im)^\s*#*\s*(?:references|bibliography)\b", source.get("snippet") or "")[0]
    label = re.search(r"(?i)\bdoi\s*:\s*(?:https?://(?:dx\.)?doi.org/)?(10\.\d{4,9}/\S+)", excerpt)
    for value in (source.get("doi"), path, label[1] if label else ""):
        match = re.search(r"(?i)\b10\.\d{4,9}/[-._;()/:a-z0-9]+", str(value or ""))
        if match:
            return re.sub(r"(?i)\.pdf$", "", match[0].rstrip(".,;:"))
    rsc = re.fullmatch(r"([a-z]\d[a-z]{2}\d{5}[a-z])(?:_\d+)?\.pdf",
                       path.rsplit("/", 1)[-1], re.I)
    if rsc:
        return "10.1039/" + rsc[1].lower()
    if url.hostname in {"www.nature.com", "nature.com"}:
        nature = re.fullmatch(r"/articles/(s\d{5}-\d{3}-\d+-[a-z0-9])(?:\.pdf)?/?", path, re.I)
        if nature:
            prefix = "10.1057/" if nature[1].lower().startswith("s41599-") else "10.1038/"
            return prefix + nature[1]
    return None


def arxiv_identifier(source: dict) -> str | None:
    url = urlsplit(source.get("url") or "")
    pattern = r"(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5})(?:v\d+)?"
    explicit = source.get("arxiv_id") or source.get("eprint")
    match = re.fullmatch(pattern, str(explicit or ""))
    if match:
        return match[1]
    match = re.fullmatch(r"/paper/" + pattern + r"/?", url.path)
    if match:
        return match[1]
    if url.hostname in {"arxiv.org", "www.arxiv.org", "ar5iv.labs.arxiv.org", "export.arxiv.org"}:
        match = re.fullmatch(r"/(?:abs|pdf|html)/" + pattern + r"(?:\.pdf)?/?", url.path)
    else:
        match = re.search(r"\barXiv:\s*" + pattern + r"\b", source.get("snippet") or "", re.I)
    return match[1] if match else None



def pubmed_identifier(source: dict) -> str | None:
    parsed = urlsplit(source.get("url") or "")
    if parsed.hostname not in {"pubmed.ncbi.nlm.nih.gov", "www.pubmed.ncbi.nlm.nih.gov"}:
        return None
    match = re.fullmatch(r"/([1-9]\d{0,9})/?", parsed.path)
    return match[1] if match else None


def pubmed_summary_metadata(data: dict, pmid: str) -> dict:
    """Read the requested PMID only; do not substitute another article or infer authors."""
    result = data.get("result")
    if not isinstance(result, dict) or pmid not in result.get("uids", []):
        return {}
    record = result.get(pmid)
    if not isinstance(record, dict) or str(record.get("uid")) != pmid or record.get("error"):
        return {}
    authors = []
    for author in record.get("authors") or []:
        if isinstance(author, dict) and isinstance(author.get("name"), str):
            name = author["name"].strip()
            initials = re.fullmatch(r"(.+?) ([A-Z]{1,6})", name)
            authors.append(f"{initials[1]}, {initials[2]}" if initials else name)
    doi = next((item.get("value") for item in record.get("articleids") or []
                if isinstance(item, dict) and item.get("idtype") == "doi"), None)
    fields = citation_metadata({
        "citation_title": record.get("title"), "citation_author": authors,
        "citation_journal_title": record.get("fulljournalname") or record.get("source"),
        "citation_publication_date": record.get("epubdate") or record.get("pubdate"),
        "citation_doi": doi, "type": "article",
    })
    if fields.get("title"):
        fields["pmid"] = pmid
        return fields
    return {}


def pdf_creation_date(value: str) -> str | None:
    """PDF creation dates are provenance, not automatically publication dates."""
    if re.fullmatch(r"(?:19|20)\d{2}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            return None
    match = re.match(r"^(?:D:)?((?:19|20)\d{2})(\d{2})?(\d{2})?", value)
    if not match:
        return None
    year, month, day = match.groups()
    try:
        return date(int(year), int(month), int(day)).isoformat() if month and day else year
    except ValueError:
        return None


def is_presentation(url: str = "", title: str = "") -> bool:
    """A deck is secondary presentation evidence even on an institutional host."""
    url_hint = re.search(r"(?:^|[\W_])(?:presentations?|slides?|slide[ -]deck|retreat)(?:$|[\W_])",
                         unquote(url or ""), re.I)
    title_hint = re.search(r"\b(?:slides?|slide[ -]deck|retreat)\b|^(?:a |the )?presentation\b|\bpresentation (?:by|at|to)\b",
                           title or "", re.I)
    return bool(url_hint or title_hint)


def presentation_metadata(lines: list[str]) -> dict:
    """Use explicit cover-page labels/credentials only, never infer a presenter."""
    if not is_presentation(title=" ".join(lines[:30])):
        return {}
    result = {"type": "presentation"}
    for line in lines[:30]:
        line = line.strip()
        presenter = re.fullmatch(r"(?:Presented by[: ]+|Presenter[: ]+)(.{3,100})", line, re.I)
        credentialed = re.fullmatch(
            r"([A-Z][A-Za-z.'-]+(?: [A-Z][A-Za-z.'-]+){1,4}),\s*"
            r"(?:MD|M\.D\.|PhD|Ph\.D\.|FACP|MPH|MBA)(?:[, ].*)?", line)
        if presenter or credentialed:
            value = (presenter or credentialed)[1]
            value = re.sub(r",\s*(?:MD|M\.D\.|PhD|Ph\.D\.|FACP|MPH|MBA)\b.*", "", value)
            result.setdefault("author", value)
        organization = re.fullmatch(r"(.{3,140}?)\s+(?:Retreat|Presentation|Slide Deck)", line, re.I)
        if organization and re.search(r"\b(?:System|University|Department|Institute|Agency|Council|Organization)\b", organization[1]):
            result.setdefault("institution", organization[1])
        if re.fullmatch(r"[A-Za-z]{3,9} \d{1,2},? (?:19|20)\d{2}", line):
            result.setdefault("publication_date", line)
    return result


def lead_author(source: dict) -> str:
    """Short attribution for the evidence blocks, independent of BibTeX formatting."""
    author = source.get("author") or (source.get("citation_metadata") or {}).get("author") or ""
    return str(author).split(" and ")[0][:60]


def catalogue_metadata(snippet: str) -> dict:
    """Parse labelled technical report records only, never dates in ordinary prose."""
    number = re.search(r"(?i)\b(?:NBSIR|NISTIR|NIST\s+IR)\s+\d{2,4}-\d{3,6}\b", snippet)
    if not number:
        return {}
    result = {"number": number[0], "type": "techreport"}
    date_match = re.search(r"(?i)\b(?:January|February|March|April|May|June|July|August|September|"
                           r"October|November|December)\s+((?:19|20)\d{2})\b", snippet[number.end():])
    if date_match:
        result["publication_year"] = date_match[1]
    agency = re.search(r"(?i)\b(?:National Bureau of Standards|National Institute of Standards and Technology)\b", snippet)
    if agency:
        result["institution"] = agency[0]
    authors = re.search(r"(?im)^[ \t]*Authors?\s*:?[ \t]+(.+?)(?=\s+(?:Title|Corporate|Report|Institution)\b|$)", snippet)
    if authors:
        names = [name.strip() for name in authors[1].split("|") if name.strip()]
        if names:
            result["author"] = " and ".join(names)
    return result


def publication_year(source: dict) -> str | None:
    year = r"((?:19|20)\d{2})"
    for key in ("document_year", "publication_year", "year", "published_date", "publication_date", "datePublished"):
        match = re.search(r"(?<!\d)" + year + r"(?!\d)", str(source.get(key) or ""))
        if match:
            return match[1]
    # Study periods and forecast horizons in free text are not publication dates.
    match = re.search(
        r"\b(?:released|first published|published(?: online)?|publication date)\s*[:,-]?\s*"
        r"(?:(?:in|on)\s+)?(?:(?:[A-Za-z]{3,9}|\d{1,2})[ ,/-]+){0,3}" + year + r"\b",
        source.get("snippet") or "", re.I)
    if match:
        return match[1]
    url = urlsplit(source.get("url") or "")
    # An upload folder can postdate the publication by years.
    filename = unquote(url.path.rsplit("/", 1)[-1])
    match = re.search(r"(?i)(?:^|[-_ ])" + year + r"(?:[-_ ][a-z0-9]+)*\.pdf$", filename)
    if match and (re.search(r"(?i)(?:^|[-_ ])(?:et[-_ ]al|paper|report|preprint)(?=[-_. ])", filename)
                  or (re.search(r"[-_]" + year + r"\.pdf$", filename, re.I)
                      and not re.search(r"(?i)(?:^|[-_])(?:for|by)[-_]" + year + r"\.pdf$", filename))):
        return match[1]
    doi = source_doi(source)
    nature = re.fullmatch(r"10\.10(?:38|57)/s\d{5}-(\d{3})-\d+-[a-z0-9]", doi or "", re.I)
    if nature and 0 < int(nature[1]) < 100:
        return str(2000 + int(nature[1]))
    arxiv_id = arxiv_identifier(source)
    if arxiv_id:
        return "20" + arxiv_id[:2]

    path = unquote(url.path)
    match = re.search(r"(?i)(?:^|[-_/])(?:0?[1-9]|[12]\d|3[01])[-_]"
                          r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[-_]"
                          + year + r"(?=[._/-]|$)", path)
    if not match:
        # Conference IDs in filenames, excluding ordinary study-period slugs.
        match = re.search(r"(?:^|[_-])[A-Z]{3,12}_" + year + r"(?=[_.-]|$)", path.rsplit("/", 1)[-1])
    if not match:
        match = re.search(r"(?i)(?:^|[/_-])(?:ERP-|notices/)" + year + r"(?=[._/-]|$)", path)
    # Only a proper dated article path, never a bare upload folder for a PDF.
    if not match and not path.lower().endswith(".pdf"):
        match = re.search(r"/" + year + r"[-/](?:0?[1-9]|1[0-2])(?:[-/]|$)", path)
    if not match:
        match = re.search(r"\bUpdated\s*:\s*" + year + r"\b", source.get("snippet") or "", re.I)
    return match[1] if match else None


def citation_metadata(record: dict) -> dict:
    """Extract publication fields. The caller consumes the abstract before persistence."""
    values = {}
    if isinstance(record.get("metadata"), dict):
        record = {**record["metadata"], **record}
    for key, aliases in {
        "author": ("citation_author", "citation_authors", "authors", "author", "dc.creator"),
        "journal": ("citation_journal_title", "journal", "journal_title", "prism.publicationname"),
        "abstract": ("citation_abstract", "abstract"),
        "venue": ("venue", "citation_conference_title", "booktitle"),
        "publisher": ("citation_publisher", "publisher", "dc.publisher", "og:site_name"),
        "institution": ("citation_institution", "citation_dissertation_institution", "citation_technical_report_institution",
                        "institution", "school"),
        "doi": ("citation_doi", "doi", "prism.doi", "dc.identifier"),
        "arxiv_id": ("citation_arxiv_id", "arxiv_id"),
        "publication_date": ("citation_publication_date", "citation_online_date", "citation_date", "datePublished",
                             "publication_date", "published_date", "year", "dc.date.issued", "article:published_time", "dc.date"),
        "type": ("citation_dissertation_type", "thesis_type", "entry_type", "type", "dc.type"),
        "title": ("citation_title", "dc.title", "og:title"),
    }.items():
        for alias in aliases:
            raw = record.get(alias)
            if not raw:
                continue
            entries = raw if isinstance(raw, list) else [raw]
            names = []
            if key == "author" and len(entries) == 1 and isinstance(entries[0], str):
                entries = entries[0].split(";")
            for part in entries:
                if isinstance(part, dict):
                    part = part.get("name") or " ".join(
                        value for value in (part.get("given") or part.get("givenName"),
                                            part.get("family") or part.get("familyName"))
                        if isinstance(value, str)
                    )
                if isinstance(part, (str, int)) and str(part).strip():
                    names.append(" ".join(str(part).split()))
            if names:
                values[key] = " and ".join(dict.fromkeys(names)) if key == "author" else names[0]
                break
    for key in ("document_year", "publication_year"):
        raw = str(record.get(key) or "")
        if re.fullmatch(r"(?:19|20)\d{2}", raw):
            values[key] = raw
    if record.get("pdf_creation_date"):
        parsed = pdf_creation_date(str(record["pdf_creation_date"]))
        if parsed:
            values["pdf_creation_date"] = parsed
    if record.get("year_provenance") in {"document_title", "pdf_creation_date", "explicit_document_date"}:
        values["year_provenance"] = record["year_provenance"]
    if re.fullmatch(r"[1-9]\d{0,9}", str(record.get("pmid") or "")):
        values["pmid"] = str(record["pmid"])
    if "arxiv_id" in values:
        identifier = arxiv_identifier({"arxiv_id": values.pop("arxiv_id")})
        if identifier:
            values["arxiv_id"] = identifier
    if "doi" in values:
        normalized = source_doi({"doi": values.pop("doi")})
        if normalized:
            values["doi"] = normalized
    if record.get("citation_conference_title") or record.get("booktitle"):
        values.setdefault("type", "inproceedings")
    if record.get("citation_technical_report_institution"):
        values.setdefault("type", "report")
    if re.search(r"(?i)\b(?:pubmed central|pmc|ncbi|national center for biotechnology information)\b",
                 values.get("publisher", "")):
        values.pop("publisher")
    return values


def linked_metadata(document) -> dict:
    """Read a single publication node, ignoring navigation and related articles."""
    nodes = document if isinstance(document, list) else [document]
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if isinstance(node.get("@graph"), list):
            article = linked_metadata(node["@graph"])
            if article:
                return article
        kind = node.get("@type")
        if isinstance(kind, list):
            kind = next((value for value in kind if value in ("ScholarlyArticle", "Report", "Article")), None)
        if kind not in ("Article", "ScholarlyArticle", "NewsArticle", "Report", "TechArticle"):
            continue
        container = node.get("isPartOf") or {}
        journal = container.get("name") if isinstance(container, dict) else None
        identifier = node.get("identifier")
        if isinstance(identifier, dict):
            identifier = identifier.get("value")
        return citation_metadata({
            "abstract": node.get("abstract"),
            "citation_title": node.get("headline") or node.get("name"),
            "citation_author": node.get("author"),
            "citation_journal_title": journal if kind == "ScholarlyArticle" or (
                isinstance(container, dict) and container.get("@type") == "Periodical") else None,
            "citation_publication_date": node.get("datePublished"),
            "citation_doi": node.get("doi") or identifier or node.get("sameAs"),
            "citation_publisher": node.get("publisher"),
            "institution": (node.get("sourceOrganization") or node.get("publisher")) if kind == "Report" else None,
            "type": {"ScholarlyArticle": "article", "Report": "report"}.get(kind),
        })
    return {}


def crossref_metadata(data: dict, doi: str) -> dict:
    record = data.get("message")
    if not isinstance(record, dict) or str(record.get("DOI", doi)).lower() != doi.lower():
        return {}
    date_info = record.get("published") or record.get("published-print") or record.get("published-online") or {}
    parts = date_info.get("date-parts") or [[]]
    year = parts[0][0] if parts[0] else None
    return citation_metadata({
        "citation_title": record.get("title"), "author": record.get("author"),
        "year": year if isinstance(year, int) and 1900 <= year <= 2099 else None, "type": record.get("type"),
        "abstract": record.get("abstract"),
        "venue": record.get("container-title") if record.get("type") == "proceedings-article" else None,
        "journal": record.get("container-title") if record.get("type") == "journal-article" else None,
        "institution": record.get("institution"), "publisher": record.get("publisher"),
        "doi": doi,
    })


def crossref_title_metadata(data: dict, title: str) -> dict:
    """Accept only near-exact, publication-level title matches, never a topical hit."""
    def normalized(value):
        return " ".join(re.findall(r"\w+", value.casefold()))
    wanted = normalized(title)
    if len(wanted.split()) < 3:
        return {}
    message = data.get("message")
    items = message.get("items", []) if isinstance(message, dict) else []
    matches = []
    for record in items if isinstance(items, list) else []:
        if not isinstance(record, dict):
            continue
        names = record.get("title") or []
        name = names[0] if isinstance(names, list) and names else names if isinstance(names, str) else ""
        doi = source_doi({"doi": record.get("DOI")})
        if not isinstance(name, str) or not doi:
            continue
        similarity = SequenceMatcher(None, wanted, normalized(name)).ratio()
        if similarity >= 0.90:
            matches.append((similarity, crossref_metadata({"message": record}, doi)))
    return max(matches, key=lambda pair: pair[0])[1] if matches else {}


_CONFERENCE = re.compile(r"(?i)\b(?:proceedings of|ICPC|ICSE|CHI|LLM4Code|international conference|workshop on)\b")


def arxiv_metadata(data: bytes, identifier: str) -> dict:
    from xml.etree import ElementTree as ET

    try:
        feed = ET.fromstring(data)
    except ET.ParseError:
        return {}
    for entry in feed.iterfind(".//{*}entry"):
        url = entry.findtext("{*}id", "").strip()
        if arxiv_identifier({"url": url}) != identifier:
            continue
        venue = entry.findtext("{*}journal_ref")
        comment = entry.findtext("{*}comment", "")
        if not venue and _CONFERENCE.search(comment):
            venue = comment
        return citation_metadata({
            "arxiv_id": identifier,
            "abstract": entry.findtext("{*}summary"),
            "venue": venue,
            "citation_title": entry.findtext("{*}title"),
            "published_date": entry.findtext("{*}published"),
            "authors": [name.text for name in entry.findall("{*}author/{*}name")],
            "doi": entry.findtext("{*}doi"),
        })
    return {}


def _entry_type(source: dict) -> str:
    url = urlsplit(source["url"])
    host = url.hostname or ""
    kind = str(source.get("type") or "").lower()
    label = " ".join([kind, source["title"], (source.get("snippet") or "")[:500]])
    venue = source.get("venue") or source.get("journal") or ""
    if (source.get("citation_conference_title") or source.get("booktitle") or _CONFERENCE.search(venue)
            or kind in {"conference", "proceedings", "conference paper", "conference-paper",
                        "proceedings-article", "inproceedings"}):
        return "inproceedings"
    if re.search(r"(?i)\b(?:ph\.?d\.?(?: thesis)?|phdthesis|doctoral (?:thesis|dissertation)|doctor of philosophy)\b", label):
        return "phdthesis"
    if re.search(r"(?i)\b(?:master(?:'s|s)? (?:degree |research )?thesis|mastersthesis|master of (?:arts|science))\b", label):
        return "mastersthesis"
    if (re.search(r"(?i)\b(?:policy report|working paper|technical report|government report|techreport)\b", label)
            or kind in {"report", "technical-report", "techreport"}
            or (re.search(r"\.gov(?:\.[a-z]+)?$", host) and re.search(r"\breport\b", source["title"], re.I))):
        return "techreport"
    if (source.get("journal") or kind in {"article", "journal-article", "journalarticle"}
            or host in {"pmc.ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov", "ieeexplore.ieee.org"}
            or (host in {"nature.com", "www.nature.com", "link.springer.com", "www.sciencedirect.com",
                         "sciencedirect.com"} and "/article" in url.path)):
        return "article"
    return "misc"


def _tex(text: str) -> str:
    return re.sub(r"[\\{}%&$#_~^]", lambda m: {
        "\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"
    }.get(m[0], "\\" + m[0]), text)


def _key(author: str, title: str, year: str | None) -> str:
    first = author.split(" and ")[0].split(",", 1)[0].split()
    words = ([first[-1]] if first else []) + title.split()
    stop = {"the", "an", "a", "pdf", "item", "of", "in", "on", "how", "key", "however",
            "therefore", "data", "assess", "temporarily", "template", "paper", "report"}
    stop.update({"is", "generative", "analyzing", "analysing", "are", "was", "with",
                 "for", "and", "versus", "to"})
    tokens = []
    for word in words:
        word = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode()
        token = re.sub("[^a-z0-9]", "", word.lower())
        if (token and token[0].isalpha() and token not in stop
                and not re.fullmatch(r"[a-z]{2,7}\d{2,}", token)):
            tokens.append(token)
            if first or len(tokens) == 2:
                break
    if len(tokens) == 1 and not year and not first:
        tokens.append("reference")
    return "_".join((tokens or ["untitled", "reference"]) + ([year] if year else []))


def bibtex_entry(source: dict, used_keys: set[str] | None = None) -> str:
    source = {**source, **(source.get("citation_metadata") or {})}
    meta = citation_metadata(source)
    row = {**source, **meta, "title": source["title"]}
    title = display_title(source["title"])
    year = publication_year(row)
    kind = _entry_type(row)
    key = base = _key(row.get("author") or "", title, year)
    if used_keys is not None:
        number = 2
        while key in used_keys:
            key = f"{base}_{number}"
            number += 1
        used_keys.add(key)
    fields = {}
    if meta.get("author"):
        fields["author"] = _tex(meta["author"])
    fields["title"] = _ACRONYMS.sub(r"{\g<0>}", _tex(title))
    if year:
        fields["year"] = year
    if kind == "article" and (meta.get("journal") or meta.get("venue")):
        fields["journal"] = _tex(meta.get("journal") or meta["venue"])
    elif kind.endswith("thesis") and meta.get("institution"):
        fields["school"] = _tex(meta["institution"])
    elif meta.get("institution"):
        institution = meta["institution"].strip()
        # An academic department alone does not identify the preprint publisher.
        if not (arxiv_identifier(row) or "arxiv.org" in row["url"].lower()) or re.fullmatch(
                r"(?:University of |Institute of |(?:[\w.-]+ ){1,7}(?:University|Institute|Laboratory|Laboratories)\b)"
                r"[\w .&'-]*", institution):
            fields["institution"] = _tex(institution)
    if kind == "techreport" and row.get("number"):
        fields["number"] = _tex(row["number"])
    if meta.get("publisher"):
        fields["publisher"] = _tex(meta["publisher"])
    if kind == "inproceedings":
        venue = meta.get("venue") or meta.get("journal")
        if venue:
            fields["booktitle"] = _tex(venue)
    elif meta.get("venue") and kind != "article":
        fields["howpublished"] = _tex(meta["venue"])
    doi = source_doi(row)
    if doi:
        fields["doi"] = doi
    arxiv = arxiv_identifier(row)
    if arxiv:
        fields.update(eprint=arxiv, archivePrefix="arXiv")
    # Preserve the clickable link for traditional BibTeX styles that ignore url.
    link = row["url"].replace("{", "%7B").replace("}", "%7D")
    if kind == "misc" and "howpublished" not in fields:
        fields["howpublished"] = r"\url{" + link + "}"
    else:
        fields["url"] = link
    fields["note"] = f"Accessed: {date.today().isoformat()}"
    entries = ",\n".join(f"  {field} = {{{value}}}" for field, value in fields.items())
    return f"@{kind}{{{key},\n{entries}\n}}"
