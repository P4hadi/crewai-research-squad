# BTech Project Report — Autonomous Research Assistant Crew

**Developer:** P4hadi
**Year:** 2026
**Domain:** Artificial Intelligence & Machine Learning

---

## 1. Executive Summary

Automated academic research has always suffered from three compounding problems: large language models hallucinate facts, their training data has a hard cutoff that leaves them blind to anything published after it, and the web itself fights back — Cloudflare walls, rate limits, and JavaScript-rendered pages defeat naive scrapers within seconds. I built the **Autonomous Research Assistant Crew** to attack all three problems at once. It is a production-grade, full-stack, multi-agent platform that autonomously researches, verifies, and synthesizes publication-ready literature reviews, grounded in live 2026 web intelligence, with a human reviewer sitting in the loop before any final synthesis happens.

The system is built on a five-agent CrewAI pipeline (Planner, Searcher, Reader, Critic, Writer) running sequentially over a FastAPI async backend, an SQLite persistence layer, and a Streamlit dashboard. Retrieval is handled by a hybrid three-tier pipeline — Tavily AI for search and fast extraction, with an Apify `website-content-crawler` fallback for the pages that resist everything else. Every prompt is anchored to 2026 as the current year, and every generated report is cross-checked against live approved sources before it is written. The result is a tool that turns a one-line research topic into a 1,500+ word, citation-rich, 2026-aware literature review in minutes, with the human researcher retaining veto power over the evidence base.

---

## 2. Problem Statement

Manual literature review is slow, repetitive, and error-prone. A graduate student can spend days chasing references, only to discover that half the sources are paywalled, outdated, or simply unavailable. Automated alternatives exist, but they trade speed for trust: LLMs confabulate citations, scrapers get blocked by anti-bot layers, and fully autonomous pipelines make it impossible for a researcher to catch a bad source before it contaminates the final document.

The specific gaps I set out to close:

- **Hallucination and fabricated citations.** Generic LLMs invent plausible-sounding references. The system must only cite URLs that were actually retrieved and approved.
- **Training-data staleness.** Models trained on 2022-era data confidently report 2022 as "the current year." The platform must inject an explicit 2026 temporal context into every agent and task.
- **Anti-bot scraping failures.** Playwright and `requests`-based scrapers are routinely blocked by Cloudflare and JavaScript gating. A managed extraction API with a deep-crawl fallback is required.
- **No human oversight.** Fully autonomous synthesis is dangerous for academic work. A Human-in-the-Loop (HITL) approval gate between research and writing is non-negotiable.
- **Fragile async state.** Long-running agent crews must not block the web server or corrupt database sessions.

---

## 3. Complete Tools & Technology Stack

| Category | Technology | Role in the Project |
|---|---|---|
| **Orchestration & AI** | CrewAI (≥ 0.86.0) | Sequential 5-agent pipeline: Planner → Searcher → Reader → Critic → Writer, with context chaining between tasks |
| **Orchestration & AI** | LiteLLM (≥ 1.50.0) | Unified multi-provider LLM abstraction |
| **Orchestration & AI** | Google Gemini / Groq Cloud / Ollama | Switchable LLM backends via `LLM_PROVIDER` env var, instantiated once through a singleton `_SHARED_LLM` factory |
| **Hybrid Retrieval (Tier 1)** | Tavily AI Search API | Semantic web search with advanced depth; returns ranked results with AI-generated answers |
| **Hybrid Retrieval (Tier 2)** | Tavily AI Extract API | Fast markdown extraction from a single URL; treated as the fast path |
| **Hybrid Retrieval (Tier 3)** | `apify-client` (≥ 1.6.0) + `apify/website-content-crawler` Actor | Deep-extraction fallback for JS-heavy, thin-content, or bot-protected pages; single-page crawl with `maxCrawlPages: 1`, `maxCrawlDepth: 0`, 45-second timeout |
| **Backend** | FastAPI (≥ 0.112.0) + Uvicorn | Async REST API with `BackgroundTasks` for non-blocking crew execution |
| **Backend** | Pydantic (≥ 2.8.0) | Request/response schema validation (`SessionCreate`, `SourceResponse`, `SourceApprove`, `SessionStatus`) |
| **Persistence** | SQLite + SQLAlchemy + aiosqlite | Async session/source/article storage with `AsyncSessionLocal` and `expire_on_commit=False` |
| **Frontend** | Streamlit (≥ 1.38.0) | Interactive dashboard: session history sidebar, real-time log expander, live document stream, HITL checkbox approval UI, markdown download button, 10-second request timeouts |
| **Reliability** | `tenacity` (≥ 8.2.0) | `@retry` decorators with exponential backoff on both Tavily search and scrape tools |
| **Config & Security** | `python-dotenv` (≥ 1.0.1) | `.env` credential isolation; `.env.example` template shipped; `.env` gitignored |
| **Parsing & Utilities** | `requests`, `beautifulsoup4`, `pyyaml`, Python `logging` | HTTP calls, HTML parsing, YAML prompt loading, structured logging replacing `print()` |
| **DevOps** | Git / GitHub, `.gitignore` | Version control; ignores `venv/`, `.env`, `__pycache__/`, `research.db`, `output/*.md`, `*.log` |

---

## 4. System Architecture & End-to-End Workflow

### 4.1 Data Flow

1. **Topic submission.** The user enters a research topic in the Streamlit dashboard. The frontend POSTs to `/sessions`, which creates a `ResearchSession` row (status `pending`) and schedules `run_research_phase_task` as a FastAPI `BackgroundTask`.
2. **Research phase (CrewAI).** The background task instantiates `HierarchicalResearchCrew` and runs `crew.run_research_phase(topic)` in a thread via `asyncio.to_thread`. The five agents execute sequentially:
   - **Planner** decomposes the topic into 3–5 sub-queries and evaluation criteria.
   - **Searcher** runs Tavily searches per sub-query.
   - **Reader** scrapes candidate URLs with the hybrid Tavily/Apify scraper.
   - **Critic** audits extracted sources, discards weak ones, and emits a verified dossier.
3. **Source persistence.** The research result is parsed by `parse_dossier_to_sources()` in `backend/main.py`, which splits the dossier into `Source` rows (title, URL, snippet, status `pending`) and commits them. The session status moves to `awaiting_approval`.
4. **HITL approval gate.** The Streamlit UI polls session status; when it hits `awaiting_approval`, it renders checkboxes for every discovered source (default-checked). The user deselects anything they distrust and clicks **Finalize & Synthesize**.
5. **Writing phase (CrewAI).** The approval endpoint serializes the approved sources into dictionaries (avoiding SQLAlchemy detached-instance errors), sets status to `writing`, and schedules `run_writing_phase_task`. The Writer agent receives `{topic, approved_sources}` and synthesizes a 1,500+ word markdown literature review with inline citations tied to the approved URLs.
6. **Output & download.** The review is written to `output/session_<id>.md`, an `Article` row is stored, status becomes `completed`, and the frontend offers a **Download Literature Review** button.

### 4.2 Hybrid Three-Tier Retrieval Pipeline (`backend/tools/search_tools.py`)

Retrieval is deliberately layered so that no single failure mode kills a run:

- **Tier 1 — Tavily Search (`tavily_search`).** Semantic web search with `search_depth: advanced`, `max_results: 5`, `include_answer: True`. Wrapped in `@retry` with exponential backoff (3 attempts). Returns ranked results with titles, URLs, and content snippets.
- **Tier 2 — Tavily Extract (`tavily_scraper`, fast path).** POSTs to `https://api.tavily.com/extract` with the target URL. If the response contains `raw_content` or `content` of at least 500 characters, it is returned immediately (truncated to 5,000 chars). Otherwise the tool logs that Tavily returned thin content and falls through.
- **Tier 3 — Apify Fallback (`_apify_scrape`).** Triggered only when Tavily returns fewer than 500 characters, returns no results, or throws. Dynamically reads `APIFY_API_TOKEN` at call time (not import time), launches `apify/website-content-crawler` with `respectRobotsTxtFile: False` and a 45-second `timeout_secs`, then reads the run's `defaultDatasetId` via `getattr(run, "default_dataset_id", None)` to handle both dict and Pydantic `Run` objects. Extracts `markdown`/`text`/`content` from the first dataset item, truncated to 5,000 chars.
- **Graceful degradation.** If Apify is unconfigured or errors, the tool returns a clearly-marked `[ERROR] Extraction failed for {url}…` message rather than crashing the crew, letting the Reader agent skip the URL and rely on other approved sources.

---

## 5. Engineering Challenges & Solutions

**Cloudflare and anti-bot blocks.** My first scraper used Playwright and `requests` directly; within a day of testing it was being blocked by Cloudflare interstitials and JavaScript gating on roughly a third of target sites. I pivoted the entire retrieval layer to Tavily's managed API, which handles anti-bot evasion server-side, and added Apify's `website-content-crawler` as a Tier 3 deep-extraction fallback for the pages Tavily's fast extract couldn't handle. The result is that scraping no longer depends on the machine running the crew.

**`{topic}` context loss in the Writer.** Early runs produced generic essays because the writing task wasn't receiving the approved sources. The root cause was that `crew.kickoff(inputs={"topic": topic, "approved_sources": approved_sources})` was being called without `approved_sources` in the inputs dict. I fixed `HierarchicalResearchCrew.run_writing_phase` to pass both variables, and confirmed the `{approved_sources}` placeholder in `tasks.yaml` resolves correctly.

**Overly aggressive Critic filtering.** The Critic was rejecting nearly every source as "not prestigious enough," leaving the Writer with nothing to cite. I relaxed the critic task description to retain any source providing relevant technical data, code snippets, or factual evidence, and added an explicit 2026-context directive so it stops treating current Tavily data as stale.

**2022 date hallucination.** Despite the model being prompted with 2026, it kept falling back to 2022 as "the current year" out of training-data habit. I enforced temporal grounding in three places: the agent backstories in `agents.yaml` (Critic and Writer both carry `CRITICAL TEMPORAL DIRECTIVE` blocks), the task descriptions in `tasks.yaml` (writing task opens with `CURRENT YEAR: 2026`), and the agent goals. The Writer is also explicitly told never to hallucinate 2022 dates and to treat all incoming Tavily data as 2026 intelligence.

**Apify Pydantic/dict dataset ID handling.** The `apify-client` `Run` object is a Pydantic model, not a dict, so `run["defaultDatasetId"]` threw `TypeError`. I switched to `run.get("defaultDatasetId") if isinstance(run, dict) else getattr(run, "default_dataset_id", None)`, which handles both representations.

**Stale `APIFY_API_TOKEN` at import time.** The token was originally read once at module import, so changing `.env` required a server restart. I moved the `os.getenv("APIFY_API_TOKEN")` call inside `_apify_scrape()` so it reads fresh on every invocation.

**SQLAlchemy detached-instance errors.** Passing ORM `Source` objects from the async request session into the background writing task caused `DetachedInstanceError`. I fixed the approval endpoint to serialize each approved source into a plain dict (`title`, `snippet`, `url`) before handing it to the background task.

**UI timeouts and refresh.** Streamlit requests were hanging indefinitely when the backend was busy. I added `timeout=10` to every `requests` call in `frontend/app.py` and implemented 3-second polling with `time.sleep()` + `st.rerun()` so the dashboard reflects live crew progress without manual refresh.

**Contrast/theming errors.** Custom CSS injections broke Streamlit's native theming. I removed all custom CSS and relied on native components, which restored correct light/dark rendering.

---

## 6. Testing, Results & Future Scope

### 6.1 End-to-End Validation

- **Research phase:** Verified that a topic like "Quantum Computing Trends 2026" produces a structured plan, 5+ candidate URLs, extracted content, and a verified source dossier with no 2022 date hallucinations.
- **HITL gate:** Confirmed sources are persisted before status transitions to `awaiting_approval`, and that approving a subset correctly flows only those sources into the writing phase.
- **Writing phase:** Confirmed the Writer produces 1,500+ word markdown output with inline citations matching approved URLs, written with 2026 temporal framing.
- **Hybrid scraper:** Confirmed Apify fallback triggers when Tavily returns thin content, and that the pipeline degrades gracefully when `APIFY_API_TOKEN` is absent.
- **Resilience:** Verified retry logic, timeouts, and graceful error handling across both APIs.

### 6.2 Security Practices

- `.env` (containing all API keys) is gitignored; only `.env.example` is committed.
- `venv/`, `research.db`, `output/*.md`, `*.log`, and `__pycache__/` are excluded from version control.
- No credentials are hardcoded; all secrets are read via `os.getenv`.
- The frontend never touches the database directly — all access goes through the FastAPI REST layer.

### 6.3 Future Scope

- **Multi-modal sources.** Extend the Reader to ingest PDFs and ArXiv papers, not just web pages.
- **Vector memory.** Add a vector store (e.g., ChromaDB) so the Critic can cross-check claims across sessions, not just within one run.
- **Streaming output.** Replace polling with server-sent events for true real-time token streaming from the Writer.
- **Deployment.** Containerize with Docker and deploy the backend on a cloud provider with managed Postgres replacing SQLite.
- **Evaluation harness.** Add an automated benchmark that scores generated reviews for citation accuracy, temporal correctness, and coverage against a gold-standard reference set.
- **Multi-language support.** Allow research topics and outputs in languages other than English.

---

## 7. Conclusion

The Autonomous Research Assistant Crew demonstrates that a carefully engineered multi-agent system can produce trustworthy, citation-grounded academic literature reviews without sacrificing human oversight. By combining live retrieval (Tavily + Apify), strict temporal grounding (2026), a relaxed-but-rigorous Critic, and a Human-in-the-Loop approval gate, the platform avoids the three failure modes that plague automated research tools: hallucination, staleness, and silent scraping failure. The codebase is structured, documented, and ready for B.Tech evaluation and further extension.

---

*Report generated for B.Tech Major Project evaluation — 2026.*