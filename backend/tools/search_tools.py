"""Managed Search and Scraping Tools utilizing Tavily AI API for guaranteed anti-bot bypass."""

import os
from typing import Any, Dict, List
from crewai.tools import tool
import requests
from dotenv import load_dotenv

load_dotenv()

@tool("Tavily AI Search")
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
        "max_results": 5,
        "include_answer": True
    }

    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code != 200:
            return f"Tavily API error: Status code {response.status_code}"

        data = response.json()
        formatted_results = []

        if "answer" in data and data["answer"]:
            formatted_results.append(f"### Direct AI Answer:\n{data['answer']}\n")

        for i, item in enumerate(data.get("results", []), start=1):
            title = item.get("title", "No Title")
            source_url = item.get("url", "")
            content = item.get("content", "No content available.")
            formatted_results.append(
                f"### Result {i}: {title}\n- **URL:** {source_url}\n- **Content:** {content}\n"
            )

        return "\n".join(formatted_results)
    except Exception as exc:
        return f"Error executing Tavily search: {str(exc)}"

@tool("Tavily AI Scraper")
def tavily_scraper(url: str) -> str:
    """Extract clean, markdown-formatted text content from a URL using Tavily AI extraction API."""
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return f"Error: TAVILY_API_KEY is missing. Cannot scrape {url}."

    endpoint = "https://api.tavily.com/extract"
    payload = {
        "api_key": api_key,
        "urls": [url]
    }

    try:
        response = requests.post(endpoint, json=payload, timeout=15)
        if response.status_code != 200:
            return f"Tavily Extraction error: Status code {response.status_code}"

        data = response.json()
        results = data.get("results", [])
        if not results:
            return f"No extracted content found for {url}."

        return results[0].get("raw_content", "Empty extracted content.")[:5000]
    except Exception as exc:
        return f"Error executing Tavily extraction: {str(exc)}"

# Export unified tools for CrewAI agents
free_web_search = tavily_search
scrape_tool = tavily_scraper
