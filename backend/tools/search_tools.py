"""Hybrid Multi-Tier Retrieval Pipeline: Tavily AI (Tier 1 & 2) + Apify Fallback (Tier 3)."""

import os
import logging
from typing import Any, Dict, List
from crewai.tools import tool
import requests
import re
from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Default low-authority domain blocklist to keep reports strictly professional
DEFAULT_BLOCKED_DOMAINS = {
    "instagram.com", "facebook.com", "tiktok.com", "pinterest.com",
    "quora.com", "x.com", "twitter.com", "reddit.com", "youtube.com",
    "medium.com", "blogspot.com", "wordpress.com", "swiftorial.com",
    "geeksforgeeks.org", "tutorialspoint.com"
}

def extract_key_sentences(text: str, query: str, max_chars: int = 450) -> str:
    """Zero-dependency extractive pre-filter to cut Groq token usage.

    Splits text into sentences, scores each by query keyword overlap + presence of
    quantitative/factual markers (digits, %, Rs, ₹, $, years 20xx), and keeps only
    the highest-value sentences up to max_chars.
    """
    if not text or len(text.strip()) <= max_chars:
        return text or ""

    # Split into sentences using punctuation boundaries
    raw_sentences = re.split(r'(?<=[.!?])\s+', text)
    if not raw_sentences:
        return text[:max_chars]

    query_words = {w.lower() for w in re.findall(r'\w+', query) if len(w) > 2}

    scored = []
    for s in raw_sentences:
        s_lower = s.lower()
        score = 0
        # Keyword overlap bonus
        for qw in query_words:
            if qw in s_lower:
                score += 3
        # Quantitative/factual marker bonus (digits, symbols, years)
        if re.search(r'\d', s):
            score += 2
        if any(sym in s for sym in ['%', '₹', 'Rs', '$', '€', 'INR', 'USD']):
            score += 3
        if re.search(r'20\d{2}', s):  # 20xx years
            score += 2

        # Penalize very short fragment sentences
        if len(s.strip()) < 20:
            score -= 1

        scored.append((score, s.strip()))

    # Sort descending by score, maintaining relative order for ties where possible
    scored.sort(key=lambda x: x[0], reverse=True)

    kept = []
    current_len = 0
    # Add a mandatory filter for high-signal sentences only
    for score, s in scored:
        # Require at least score >= 3 (e.g., keyword match) to include in the output
        if score < 3:
            continue
        if current_len + len(s) + 1 <= max_chars:
            kept.append(s)
            current_len += len(s) + 1
        else:
            break

    # If filter was too aggressive, fallback to original raw text
    return " ".join(kept) if kept else text[:max_chars]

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

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def execute_tavily_search(query: str) -> str:
    """Core Tavily search logic in plain Python (zero CrewAI Tool wrapper overhead)."""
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
    # Always include the low-authority blocklist, plus any user-excluded domains
    excluded_domains = set(DEFAULT_BLOCKED_DOMAINS) | set(EXCLUDED_SEARCH_DOMAINS)
    if excluded_domains:
        payload["exclude_domains"] = sorted(excluded_domains)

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
                # Store compact snippet (~600 chars) for Writer grounding
                compact_snippet = snippet[:600].strip()
                VERIFIED_SEARCH_SOURCES[source_url] = {"title": title, "snippet": compact_snippet}
            # Extractive pre-filter: keep only high-signal factual sentences (cuts Groq token usage)
            filtered_snippet = extract_key_sentences(snippet, query, max_chars=600)
            # Truncate each content snippet to ~600 chars to stay under Groq TPM limits while giving rich context
            content = (filtered_snippet[:600] + "...") if len(filtered_snippet) > 600 else filtered_snippet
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

@tool("Tavily AI Search")
def tavily_search(query: str) -> str:
    """Search the web for up-to-date facts, empirical benchmarks, and citations using Tavily AI."""
    return execute_tavily_search(query)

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
