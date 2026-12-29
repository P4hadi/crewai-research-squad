"""Offline citation metadata from approved records, publisher tags and identifiers."""

from datetime import date
import re
import unicodedata
from urllib.parse import unquote, urlsplit


_ACRONYMS = re.compile(r"\b(?:AI|LLMs?|GDP|EU|US|UK|SAEM|MCP|NIST|COVID-19|TikTok|NHS|USA|ML|GPU)\b")


def _case_word(match):
    word = match[0]
    if word == "TIKTOK":
        return "TikTok"
    if word == "LLMS":
        return "LLMs"
    return word if _ACRONYMS.fullmatch(word) else word.capitalize()


def display_title(title: str) -> str:
    pdf_badge = bool(re.match(r"(?i)^\s*\[pdf\]", title))
    title = re.sub(r"(?i)^\s*(?:\[pdf\]\s*|item\s+[-\u2013\u2014]\s+)", "", title)
    title = re.sub(r"(?i)\s*(?:[-\u2013\u2014]\s+(?:[^|]+?[-\u2013\u2014]\s+)?figshare|"
                   r"\|\s*(?:reuters institute(?: for the study of journalism)?|"
                   r"humanities and social sciences communications|sciencedirect|luminate|"
                   r"springer nature link|springerlink|nature|figshare))\s*$", "", title).strip()
    title = re.sub(r"\s+\d\s+[-\u2013\u2014]\s+[A-Z][a-z]+ [A-Z][a-z]+$", "", title)
    if pdf_badge or title.isupper():
        title = re.sub(r"\s+\d{1,3}$", "", title).strip()
    if title.isupper():
        title = re.sub(r"[\w]+(?:-19)?", _case_word, title)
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
    if url.hostname in {"www.nature.com", "nature.com"}:
        nature = re.fullmatch(r"/articles/(s41599-\d{3}-\d+-[a-z0-9])(?:\.pdf)?/?", path, re.I)
        if nature:
            return "10.1057/" + nature[1]
    return None


def arxiv_identifier(source: dict) -> str | None:
    url = urlsplit(source.get("url") or "")
    pattern = r"(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5})(?:v\d+)?"
    if url.hostname in {"arxiv.org", "www.arxiv.org"}:
        match = re.fullmatch(r"/(?:abs|pdf|html)/" + pattern + r"(?:\.pdf)?/?", url.path)
    else:
        match = re.search(r"\barXiv:\s*" + pattern + r"\b", source.get("snippet") or "", re.I)
    return match[1] if match else None


def publication_year(source: dict) -> str | None:
    year = r"((?:19|20)\d{2})"
    for key in ("publication_year", "year", "published_date", "publication_date", "datePublished"):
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
    if match and re.search(r"(?i)(?:^|[-_ ])(?:et[-_ ]al|paper|report|preprint)(?=[-_. ])", filename):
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
    # Only a proper dated article path, never a bare upload folder for a PDF.
    if not match and not path.lower().endswith(".pdf"):
        match = re.search(r"/" + year + r"[-/](?:0?[1-9]|1[0-2])(?:[-/]|$)", path)
    if not match:
        match = re.search(r"\bUpdated\s*:\s*" + year + r"\b", source.get("snippet") or "", re.I)
    return match[1] if match else None


def citation_metadata(record: dict) -> dict:
    """Keep just bibliographic fields; never persist page text or search queries."""
    values = {}
    if isinstance(record.get("metadata"), dict):
        record = {**record["metadata"], **record}
    for key, aliases in {
        "author": ("citation_author", "citation_authors", "authors", "author", "dc.creator"),
        "journal": ("citation_journal_title", "journal", "journal_title", "prism.publicationname"),
        "venue": ("venue", "citation_conference_title"),
        "publisher": ("citation_publisher", "publisher", "dc.publisher", "og:site_name"),
        "institution": ("citation_dissertation_institution", "citation_technical_report_institution",
                        "institution", "school"),
        "doi": ("citation_doi", "doi"),
        "publication_date": ("citation_publication_date", "citation_date", "datePublished",
                             "publication_date", "published_date", "year", "dc.date.issued", "article:published_time", "dc.date"),
        "type": ("citation_dissertation_type", "thesis_type", "entry_type", "type", "dc.type"),
        "title": ("citation_title", "dc.title"),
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
                    part = part.get("name") or " ".join(filter(None, (part.get("given"), part.get("family"))))
                if isinstance(part, (str, int)) and str(part).strip():
                    names.append(" ".join(str(part).split()))
            if names:
                values[key] = " and ".join(dict.fromkeys(names)) if key == "author" else names[0]
                break
    if "doi" in values:
        normalized = source_doi({"doi": values.pop("doi")})
        if normalized:
            values["doi"] = normalized
    if record.get("citation_conference_title"):
        values.setdefault("type", "inproceedings")
    if record.get("citation_technical_report_institution"):
        values.setdefault("type", "report")
    return values


def _entry_type(source: dict) -> str:
    url = urlsplit(source["url"])
    host = url.hostname or ""
    kind = str(source.get("type") or "").lower()
    label = " ".join([kind, source["title"], (source.get("snippet") or "")[:500]])
    if re.search(r"(?i)\b(?:ph\.?d\.?(?: thesis)?|phdthesis|doctoral (?:thesis|dissertation)|doctor of philosophy)\b", label):
        return "phdthesis"
    if re.search(r"(?i)\b(?:master(?:'s|s)? (?:degree |research )?thesis|mastersthesis|master of (?:arts|science))\b", label):
        return "mastersthesis"
    if (re.search(r"(?i)\b(?:working paper|technical report|government report|techreport)\b", label)
            or kind == "report" or (re.search(r"\.gov(?:\.[a-z]+)?$", host) and re.search(r"\breport\b", source["title"], re.I))):
        return "techreport"
    if kind in {"conference paper", "conference-paper", "inproceedings"} or source.get("citation_conference_title"):
        return "inproceedings"
    if arxiv_identifier(source):
        return "misc"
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
    for word in words:
        word = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode()
        token = re.sub("[^a-z0-9]", "", word.lower())
        if token and token[0].isalpha() and token not in {"the", "an", "a", "pdf", "item", "of", "in", "on", "how"}:
            return token + ("_" + year if year else "")
    return "source" + ("_" + year if year else "")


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
        fields["institution"] = _tex(meta["institution"])
    if meta.get("publisher"):
        fields["publisher"] = _tex(meta["publisher"])
    if meta.get("venue") and kind != "article":
        fields["booktitle" if kind == "inproceedings" else "howpublished"] = _tex(meta["venue"])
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
