"""Sentence boundaries shared by offline evidence and claim checks."""
import re

_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?!\[\d)")
_ABBREVIATION = re.compile(
    r"(?i)(?:\b(?:vs|al|fig|no|dr|mr|mrs|ms|prof|rs|s)|\be\.g|\bi\.e)\.$")


def split_sentences(text: str) -> list[str]:
    """Preserve original spans, decimals, citations and common abbreviations."""
    parts = []
    start = 0
    for boundary in _BOUNDARY.finditer(text):
        if _ABBREVIATION.search(text[:boundary.start()]):
            continue
        parts.append(text[start:boundary.start()])
        start = boundary.end()
    parts.append(text[start:])
    return [part for part in parts if part.strip()]
