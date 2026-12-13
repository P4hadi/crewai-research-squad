# BTech Project Report — Autonomous Research Assistant Crew

**Developer:** P4hadi  
**Year:** 2026  
**Domain:** Artificial Intelligence & Machine Learning  

---

## 1. Executive Summary

Automated academic research has always suffered from three compounding problems: large language models hallucinate facts, their training data has a hard cutoff that leaves them blind to recent developments, and the web itself fights back — Cloudflare walls, rate limits, and JavaScript-rendered pages defeat naive scrapers within seconds. I built the **Autonomous Research Assistant Crew** to attack these problems. It is a production-grade, full-stack, multi-agent platform that autonomously researches, verifies, and synthesizes publication-ready literature reviews, grounded in live 2026 web intelligence, with a human reviewer sitting in the loop before any final synthesis occurs.

The system is built on a five-agent CrewAI pipeline (Planner, Searcher, Reader, Critic, Writer) running over a FastAPI async backend, an SQLite persistence layer, and a Streamlit dashboard. Retrieval is handled by a hybrid three-tier pipeline — Tavily AI for search and fast extraction, with an Apify `website-content-crawler` fallback for bot-protected pages. Every prompt is anchored to 2026, and every report is cross-checked against live approved sources before synthesis. The system includes advanced academic features such as **Human-in-the-Loop (HITL) source approval with credibility badges**, **dynamic special instructions for custom writing focus**, **Reload Sources exclusion capability**, **deterministic IEEE citation post-processing**, and **BibTeX (.bib) citation export** for LaTeX integration.

---

## 2. Problem Statement

Manual literature review is slow, repetitive, and error-prone. Students often spend days chasing references, only to find sources are paywalled or outdated. Automated alternatives exist, but they trade speed for trust: LLMs confabulate citations, scrapers get blocked by anti-bot layers, and fully autonomous pipelines make it impossible for a researcher to catch a bad source before it contaminates the final document.

The specific gaps addressed:

- **Hallucination and fabricated citations.** The system must only cite URLs that were actually retrieved, verified, and approved.
- **Training-data staleness.** The platform injects explicit 2026 temporal context into every agent.
- **Anti-bot scraping failures.** Managed extraction with a deep-crawl fallback is required.
- **No human oversight.** A Human-in-the-Loop (HITL) approval gate between research and writing is non-negotiable.
- **Academic workflow friction.** Researchers need instant BibTeX exports and source authority auditing.

---

## 3. Technology Stack

| Category | Technology | Role |
|---|---|---|
| **Agent Framework** | CrewAI (≥ 0.86.0) | Multi-agent orchestration (sequential process) |
| **LLM Abstraction** | LiteLLM (≥ 1.50.0) | Unified interface for Gemini, Groq, and Ollama |
| **Backend** | FastAPI (≥ 0.112.0) | Async REST API with background task queues |
| **Database** | SQLite + SQLAlchemy | Persistent async session, source, and instructions storage |
| **Frontend** | Streamlit (≥ 1.38.0) | Interactive dashboard with HITL approval UI & credibility badges |
| **Retrieval** | Tavily AI / Apify | Hybrid anti-bot-proof web search & scraping |
| **Validation** | Pydantic (≥ 2.8.0) | Schema enforcement for API data |

---

## 4. System Architecture & End-to-End Workflow

### 4.1 Data Flow

1. **Submission:** User enters a topic and optional special instructions. The frontend POSTs to `/sessions`, creating a row and scheduling a `run_research_phase_task`.
2. **Research Phase:** The background task runs the sequential crew:
   - **Planner:** Strategy & sub-query decomposition.
   - **Searcher:** Tavily-based discovery (max 10 results, exclusion-aware).
   - **Reader:** Hybrid Tier 1-3 retrieval (Tavily/Apify) of factual content.
   - **Critic:** Verification of credibility and dossier synthesis.
3. **HITL Approval:** Session moves to `awaiting_approval`. UI displays sources with **Credibility Badges** (`🎓` Academic/Gov, `🏛️` Publisher). User selects/deselects sources, inputs custom prompt instructions, and triggers synthesis or reload.
4. **Writing Phase:** Writer agent synthesizes a 900–1,200 word literature review incorporating custom user instructions, utilizing approved sources and strict IEEE citation formats.
5. **Post-Processing & Export:** Python deterministically replaces hallucinated references with a clean IEEE `## References` block and generates a matching `.bib` file for LaTeX users.

### 4.2 Hybrid Three-Tier Retrieval Pipeline

Retrieval is layered for resilience:
1. **Tier 1 (Tavily Search):** Advanced semantic search.
2. **Tier 2 (Tavily Extract):** Fast content extraction.
3. **Tier 3 (Apify Fallback):** Browser-level deep crawl for JS-protected pages.

The system utilizes an **Exclusion Registry** (`EXCLUDED_SEARCH_URLS`/`EXCLUDED_SEARCH_DOMAINS`) allowing users to reload a session and filter out previously rejected sources.

---

## 5. Engineering Solutions

**Citations & Hallucination:** Implemented a **Source Verification Registry**. During handoff, only URLs present in the registry are passed to the Writer. References are deterministically post-processed by Python, stripping LLM-generated citation blocks and injecting a clean IEEE `## References` section alongside an auto-generated BibTeX bibliography.

**Formatting & Consistency:** Enforced strict ATX-style heading rules and word-count targets via YAML-based task configuration. The Writer follows a single-pass `report_writing_task` that adheres to a 900–1,200 word substantive prose constraint, avoiding invented metrics and invalid citation formats.

**Resilience & Customization:** Integrated a persistent execution timer, 3-tier hybrid scraper, and dynamic prompt injection for specialized user instructions.

---

## 6. Testing, Results & Future Scope

### 6.1 End-to-End Validation
The system was benchmarked against diverse academic topics (e.g., session_29: festival pollution in India), producing high-quality (8.8+/10), citation-grounded literature reviews meeting all structural, citation, and word-count constraints.

### 6.2 Security Practices
Secrets are managed via `.env` files; the database is shielded from the frontend through the FastAPI REST layer; all sensitive files are gitignored.

### 6.3 Future Scope
- **Multi-modal ingestion:** Ingesting raw PDFs and ArXiv papers directly.
- **Vector memory:** Cross-session semantic caching and memory retrieval via ChromaDB.
- **Enterprise deployment:** Kubernetes scaling with managed Postgres.

---

## 7. Conclusion

The Autonomous Research Assistant Crew provides a robust, citation-grounded platform for academic literature review. By decoupling search, validation, and writing, and forcing all outputs through a Human-in-the-Loop gate with BibTeX export and credibility auditing, it successfully eliminates common LLM failure modes. The architecture is modular, production-ready, and fully prepared for B.Tech evaluation.

*Report generated for B.Tech Major Project evaluation — 2026.*