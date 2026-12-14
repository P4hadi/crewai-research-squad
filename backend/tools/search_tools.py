"""Hybrid Multi-Tier Retrieval Pipeline: Tavily AI (Tier 1 & 2) + Apify Fallback (Tier 3)."""

import os
import logging
from typing import Any, Dict, List
from crewai.tools import tool
import requests
from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Registry of verified search URLs to prevent hallucinations (maps url -> title)
VERIFIED_SEARCH_SOURCES = {}
VERIFIED_SEARCH_URLS = set()

# URLs/domains excluded by a Reload Sources action so re-runs return different sites
EXCLUDED_SEARCH_URLS = set()
EXCLUDED_SEARCH_DOMAINS = set()

def clear_verified_sources():
    global VERIFIED_SEARCH_SOURCES, VERIFIED_SEARCH_URLS
    VERIFIED_SEARCH_SOURCES.clear()
    VERIFIED_SEARCH_URLS.clear()

@tool("Tavily AI Search")
@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def tavily_search(query: str) -> str:
    """Search the web for up-to-date facts, empirical benchmarks, and citations using Tavily AI."""
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return "Error: TAVILY_API_KEY is missing from environment variables."

    url = "https://api.tavily.com/search"
    payload = {
        "api_key": api_key,
        "query": query,
        "search_depth": "advanced",
        "max_results": 10,
        "include_answer": True
    }
    if EXCLUDED_SEARCH_URLS:
        payload["exclude_domains"] = sorted(EXCLUDED_SEARCH_DOMAINS)

    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code != 200:
            logger.warning("[Hybrid Scraper] Tavily Search API error: Status code %s", response.status_code)
            return f"Tavily API error: Status code {response.status_code}"

        data = response.json()
        formatted_results = []

        if "answer" in data and data["answer"]:
            formatted_results.append(f"### Direct AI Answer:\n{data['answer']}\n")

        for i, item in enumerate(data.get("results", []), start=1):
            title = item.get("title", "No Title")
            source_url = item.get("url", "")
            snippet = item.get("content", "No content available.")
            # Register verified URL and title/snippet mapping (skip excluded URLs/domains)
            _base_domain = source_url.split('#')[0]
            import re as _re
            _domain = _re.sub(r'https?://', '', _base_domain).split('/')[0].replace('www.', '')
            if source_url.startswith("http") and source_url not in EXCLUDED_SEARCH_URLS and _domain not in EXCLUDED_SEARCH_DOMAINS:
                VERIFIED_SEARCH_URLS.add(source_url)
                # Store compact snippet (~250 chars) for Writer grounding
                compact_snippet = snippet[:250].strip()
                VERIFIED_SEARCH_SOURCES[source_url] = {"title": title, "snippet": compact_snippet}
            # Truncate each content snippet to ~500 chars to stay under Groq TPM limits
            content = (snippet[:500] + "...") if len(snippet) > 500 else snippet
            formatted_results.append(
                f"### Result {i}: {title}\n- **URL:** {source_url}\n- **Content:** {content}\n"
            )

        result = "\n".join(formatted_results)
        # Cap total tool output to ~2,200 chars (~2,000 tokens) so each Searcher turn
        # stays comfortably under Groq's per-minute token limit.
        if len(result) > 2200:
            result = result[:2200] + "\n...(truncated to stay within model context)"
        logger.info("[Hybrid Scraper] Tavily Search returned %d chars for query '%s'.", len(result), query)
        return result
    except Exception as exc:
        logger.exception("[Hybrid Scraper] Exception in Tavily Search: %s", exc)
        return f"Error executing Tavily search: {str(exc)}"

def _apify_scrape(url: str) -> str:
    """Tier 3: Apify fallback scraper using website-content-crawler Actor."""
    api_token = os.getenv("APIFY_API_TOKEN")
    if not api_token:
        logger.info("[Hybrid Scraper] APIFY_API_TOKEN not set. Skipping Apify fallback.")
        return ""

    try:
        from apify_client import ApifyClient
        client = ApifyClient(api_token)

        run_input = {
            "startUrls": [{"url": url}],
            "maxCrawlPages": 1,
            "maxCrawlDepth": 0,
            "outputFormats": ["markdown"],
            "removeCookieWarnings": True,
            "respectRobotsTxtFile": False,
        }

        logger.info("[Hybrid Scraper] Triggering Apify for %s...", url)
        run = client.actor("apify/website-content-crawler").call(
            run_input=run_input,
            timeout_secs=45,
        )

        dataset_id = run.get("defaultDatasetId") if isinstance(run, dict) else getattr(run, "default_dataset_id", None)
        if not dataset_id:
            logger.warning("[Hybrid Scraper] Apify returned no dataset ID.")
            return ""

        dataset_items = client.dataset(dataset_id).list_items().items
        if not dataset_items:
            logger.info("[Hybrid Scraper] Apify returned no dataset items.")
            return ""

        first_item = dataset_items[0]
        content = first_item.get("markdown", "") or first_item.get("text", "") or first_item.get("content", "")
        if content:
            logger.info("[Hybrid Scraper] Apify extracted %d chars for %s.", len(content), url)
            return content[:2500]
        else:
            logger.info("[Hybrid Scraper] Apify returned empty content.")
            return ""
    except Exception as exc:
        logger.warning("[Hybrid Scraper] Apify extraction failed for %s: %s", url, exc)
        return ""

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
                tavily_content = results[0].get("raw_content", "") or results[0].get("content", "")
                if tavily_content and len(tavily_content.strip()) >= 500:
                    logger.info("[Hybrid Scraper] Tavily extracted %d chars for %s.", len(tavily_content), url)
                    return tavily_content[:2500]
                else:
                    logger.info("[Hybrid Scraper] Tavily returned thin/empty content (%d chars) for %s. Triggering Apify fallback...", len(tavily_content) if tavily_content else 0, url)
            else:
                logger.info("[Hybrid Scraper] Tavily returned no results for %s. Triggering Apify fallback...", url)
    except Exception as exc:
        logger.warning("[Hybrid Scraper] Tavily extraction exception: %s. Triggering Apify fallback...", exc)

    # Tier 3: Apify fallback
    apify_content = _apify_scrape(url)
    if apify_content:
        return apify_content

    return f"[ERROR] Extraction failed for {url} across both Tavily and Apify. Skip this URL or rely on other approved sources."

# Export unified tools for CrewAI agents
free_web_search = tavily_search
scrape_tool = tavily_scraper
