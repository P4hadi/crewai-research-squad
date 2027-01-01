"""Registry-dependent regressions opt into mocked transport explicitly."""
import pytest


@pytest.fixture(autouse=True)
def offline_title_registry(monkeypatch):
    from backend.tools import search_tools

    async def unavailable(*args, **kwargs):
        return {}

    # Legacy probe fixtures do not provide Crossref title responses. Never let a
    # new enrichment path silently make real registry requests during unit tests.
    monkeypatch.setattr(search_tools, "_lookup_title", unavailable)
    monkeypatch.setattr(search_tools, "_lookup_pubmed", unavailable)
