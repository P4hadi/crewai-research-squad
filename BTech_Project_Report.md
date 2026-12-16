# BTech Project Report — Autonomous Research Assistant Crew

**Developer:** P4hadi  
**Year:** 2026  
**Domain:** Artificial Intelligence & Machine Learning  
**Build:** v1.0 (frozen production build)

---

## 1. Executive Summary

Automated academic research has always suffered from three compounding problems: large language models hallucinate facts, their training data has a hard cutoff that leaves them blind to recent developments, and the web itself fights back — Cloudflare walls, rate limits, and JavaScript-rendered pages defeat naive scrapers within seconds. The **Autonomous Research Assistant Crew** attacks these problems directly. It is a production-grade, full-stack, multi-agent platform that autonomously researches, verifies, and synthesizes publication-ready literature reviews, grounded in live 2026 web intelligence, with a human reviewer sitting in the loop before any final synthesis occurs.

The system runs a five-agent CrewAI sequential pipeline (Planner, Searcher, Deep Parser, Editorial Critic, Academic Writer) over a FastAPI async backend, an async SQLite persistence layer, and a Streamlit dashboard. Retrieval uses a hybrid three-tier pipeline — Tavily AI Search and Extract, with an Apify `website-content-crawler` fallback for bot-protected pages. The production LLM is Groq Cloud (`groq/openai/gpt-oss-20b`) with explicit rate-limit pacing (`max_rpm=2`, `num_retries=3`) and 2,200-char Tavily output truncation sized to Groq's 8,000 TPM free-tier ceiling. A strict Tavily URL whitelist blocks hallucinated DOIs at parse time; 250-char Tavily snippets ground every Writer claim; and a deterministic post-processor rebuilds the IEEE References section and BibTeX `.bib` file from approved sources only. The final report is persisted to the SQLite `sessions.final_report` column as the single source of truth, so the Streamlit UI renders from the API — never from a fragile local file path.

---

## 2. Problem Statement

Manual literature review is slow, repetitive, and error-prone. Students often spend days chasing references, only to find sources are paywalled or outdated. Automated alternatives exist, but they trade speed for trust: LLMs confabulate citations, scrapers get blocked by anti-bot layers, retrieval payloads overflow context windows and drift off-topic, commercial LLM APIs enforce strict tokens-per-minute ceilings, and fully autonomous pipelines make it impossible for a researcher to catch a bad source before it contaminates the final document.

The specific gaps addressed:

- **Hallucinated citations.** The system must only cite URLs that Tavily actually returned, verified, and the user approved — never model-invented links such as fake DOIs.
- **Ungrounded metrics.** Numbers in the report must trace to retrieved snippet text, not to the Writer's parametric memory.
- **Context-window / TPM overflow.** Tool outputs are capped so no single turn can blow past the provider's per-minute token budget.
- **Training-data staleness.** Explicit 2026 temporal context is injected into every agent.
- **Anti-bot scraping failures.** Managed extraction with a deep-crawl fallback is required.
- **No human oversight.** A Human-in-the-Loop (HITL) approval gate between research and writing is non-negotiable.

---

## 3. Technology Stack (Frozen v1.0)

| Category | Technology | Role |
|---|---|---|
| **Agent Framework** | CrewAI (sequential process) | Five-agent orchestration split into research and writing phases |
| **LLM (production)** | Groq Cloud API — `groq/openai/gpt-oss-20b` | `max_tokens=4096`, `temperature=0.3`, `num_retries=3`; Crew `max_rpm=2`; 2,200-char Tavily cap under the 8,000 TPM ceiling |
| **LLM Abstraction** | LiteLLM | Unified provider interface (Gemini/Ollama retained as alternates) |
| **Backend** | FastAPI + Uvicorn | Async REST API with background task queues |
| **Database** | SQLite + SQLAlchemy + aiosqlite | Async persistence; `sessions.final_report` as single source of truth |
| **Frontend** | Streamlit | Dashboard with HITL approval UI, credibility badges, timer, `.md`/`.bib` downloads |
| **Retrieval** | Tavily AI / Apify | Hybrid 3-tier search & scraping with snippet truncation |
| **Validation** | Pydantic | Schema enforcement for API data |
| **Deployment** | Docker Compose | `backend` + `frontend` services; `./research.db`, `./output` volumes |

---

## 4. System Architecture & End-to-End Workflow

### 4.1 Data Flow

1. **Submission:** User enters a topic (and optional special instructions). The frontend POSTs to `/sessions`, creating a row (`status=pending`) and scheduling `run_research_phase_task`.
2. **Research Phase:** The background task runs four agents sequentially:
   - **Planner:** Strategy and sub-query decomposition.
   - **Searcher:** Tavily discovery (max 10 results, exclusion-aware); every returned URL is registered in `VERIFIED_SEARCH_SOURCES` with a 250-char compact snippet.
   - **Deep Parser (Reader):** Tier 1–3 retrieval (Tavily Extract, Apify fallback) for factual content, capped at 2,500 chars per extraction.
   - **Editorial Critic:** Relevance filtering and dossier synthesis.
   - **Whitelist parse:** `parse_dossier_to_sources` admits **only** URLs present in `VERIFIED_SEARCH_SOURCES` into the `sources` table. Any LLM-invented URL (including fake `doi.org` links) is dropped. Sources are stored as `pending`.
3. **HITL Approval:** Session moves to `awaiting_approval`. UI displays sources with **Credibility Badges** (`🎓` Academic/Gov, `🏛️` Trusted Publisher, `🌐` Wikipedia). The user selects sources, optionally writes **Special Instructions**, then approves or triggers **Reload Sources** (which blacklists current URLs/domains via `EXCLUDED_SEARCH_URLS`/`EXCLUDED_SEARCH_DOMAINS` and re-runs research).
4. **Writing Phase:** The Academic Writer synthesizes a 900–1,200 word review from the approved sources **with their snippets** (`sources_str`, kept under ~2,000–2,500 chars for TPM safety), honouring the special instructions. The prompt mandates citations in every section — explicitly every paragraph of Implementation Challenges — and forbids "Not specified in sources" columns; tables must use populateable columns (e.g. `Category | Key Evidence | Supporting Source`).
5. **Post-Processing & Export:** Python deterministically strips any hallucinated References block, rebuilds a clean IEEE `## References` from approved sources, writes `output/session_{id}.md`, generates the `.bib` file, and persists the result to `session.final_report` + `articles` row **before** marking the session `completed`.
6. **Render:** The Streamlit frontend reads `final_report` from `GET /sessions/{id}` — the database is the single source of truth across Docker container boundaries.

### 4.2 Hybrid Three-Tier Retrieval Pipeline

1. **Tier 1 (Tavily Search):** Advanced semantic search; per-result snippets truncated to ~500 chars; total tool output capped at 2,200 chars; verified URL + 250-char snippet registered per result.
2. **Tier 2 (Tavily Extract):** Fast content extraction, capped at 2,500 chars; thin results (<500 chars) fall through to Tier 3.
3. **Tier 3 (Apify Fallback):** Browser-level deep crawl for JS/bot-protected pages, capped at 2,500 chars.

The **Exclusion Registry** (`EXCLUDED_SEARCH_URLS` / `EXCLUDED_SEARCH_DOMAINS`) supports Reload Sources, and the **Verification Registry** (`VERIFIED_SEARCH_SOURCES`) is the whitelist authority for both parsing and References reconstruction.

### 4.3 Rate-Limit Engineering

Groq's free tier (`openai/gpt-oss-20b`) enforces ~8,000 TPM. The frozen configuration combines three mechanisms: tool-output capping (2,200 chars), Crew-level pacing (`max_rpm=2`, one call per ~30s), and `num_retries=3` on the shared LLM. The Writer prompt additionally avoids duplicating `{approved_sources}` a second time, halving prompt size on the writing turn.

---

## 5. Implementation Details

- **Backend (`backend/main.py`):** FastAPI app with strict status handling — `awaiting_approval` only on research success, `failed` otherwise (no silent fall-through). `parse_dossier_to_sources` enforces the Tavily whitelist. `run_writing_phase_task` builds `citable_sources` with snippets, runs the Writer, then post-processes unconditionally (file content *or* raw crew output as fallback), persisting to DB before `completed`.
- **Agents (`backend/agents/crew_agents.py`):** Shared LLM factory (`get_configured_llm`) with provider branches; Groq branch sets `max_tokens=4096`, `num_retries=3`. Five agent initializers with tool gating (Searcher → search tool, Reader → scrape tool, others tool-free) and `max_iter=3` on tool agents.
- **Tasks (`backend/tasks/crew_tasks.py`):** Factories for planning/search/reading/critic/writing tasks with explicit context chaining; `report_writing_task` loads `report_writing.yaml`.
- **Config (`backend/config/report_writing.yaml`):** Writing rules — mandatory citations in all sections including every Challenges paragraph, no invented metrics, populateable-table rule, ATX headings only, no meta-leaks, 900–1,200 words.
- **Persistence (`backend/database_async.py`):** `sessions` (incl. `special_instructions`, `final_report`), `sources`, `articles` tables; `init_db()` creates tables and migrates missing columns gracefully (safe on a fresh empty `research.db`).
- **Frontend (`frontend/app.py`):** Reads `BACKEND_URL` from env; renders report, word count, and `.md` download from API `final_report`; `.bib` download best-effort from file; credibility badges; special-instructions editor; persistent timer.
- **Docker deployment:** `Dockerfile` (python:3.10-slim; Uvicorn + Streamlit) and `docker-compose.yml` (`backend` on 8000, `frontend` on 8501; volumes `.:/app`, `./research.db:/app/research.db`, `./output:/app/output`; `GROQ_MODEL` passed through). `.dockerignore` keeps build context small.

```bash
docker compose up --build -d   # start
docker compose down            # stop (research.db / output/ persist)
```

**Fresh DB reset:** stop containers, delete `research.db`, recreate an empty file (`touch research.db`), then `docker compose up --build -d` — `init_db()` recreates all tables.

---

## 6. Results & Ablation Evaluation

Three audited sessions document the verified progression of the three hardening fixes. Each session was read end-to-end and scored against the same criteria (reference authenticity, factual grounding, table integrity, citation coverage, word count, formatting).

| Session | Stage | References | Table | Citation Coverage | Other | Verdict |
|---|---|---|---|---|---|---|
| **3 — "Pollution in India during Festivals"** | Baseline (pre-fix) | 1 hallucinated `doi.org` link with generic "Doi.org" title among 5 refs | Self-contradictory: numeric claims (`>300%`, `~40%`) alongside "Specific values not provided" on every row | Implementation Challenges: 0 citations; Strategic Conclusion: 0 citations | Writer received titles+URLs only; numbers ungrounded | ~4/10 — not showcaseable |
| **4 — "AI taking Jobs"** | URL Whitelist + Snippet Grounding | 5/5 real Tavily URLs; **0** hallucinated DOIs | Integrity fixed: no numeric claim beside "Not specified in sources" | 4 of 5 sections cited; **Implementation Challenges still 0 citations** | All metrics (58%, 98%, 13%, 285,000 firms, 62M workers…) present and citation-anchored; 1,016 body words | 7.5/10 — one section short |
| **5 — "Climate changes in India"** | Final Prompt Hardening | 5/5 authoritative real sources (IMD *MAUSAM* journal, World Bank Climate Knowledge Portal, CSE India, India Water Portal, Climate Fact Checks); 0 hallucinated DOIs | Fully populated with `Category / Sector \| Key Evidence / Trend \| Supporting Source`; zero "Not specified in sources" | **100% across all 5 body sections**; every Challenges paragraph anchored (`[1][4]`, `[3]`, `[5]`); all refs `[1]`–`[5]` used | 914 body words; ATX headings; zero meta-leaks | **8.5/10 — freeze-ready** |

**Fix-to-effect mapping:**

1. **Strict URL whitelist** (`parse_dossier_to_sources`): removed the `https://doi.org/` exception; only `VERIFIED_SEARCH_SOURCES` URLs are admitted → Session 4+ show zero fake DOIs.
2. **250-char snippet grounding** (Tavily compact snippet stored + passed in `sources_str` under ~2,000 chars): Writer metrics now trace to retrieved text → Session 4 metrics verified against snippets.
3. **Prompt hardening** (`report_writing.yaml`): (a) duplicate `{approved_sources}` replaced with "the approved sources above" (TPM headroom); (b) every Challenges paragraph must anchor to a source → Session 5 Challenges fully cited; (c) populateable-table rule → Session 5 table fully populated, zero empty columns.

### 6.1 Security Practices
Secrets are managed via `.env` (gitignored, excluded from the Docker build context); the database is shielded from the frontend behind the FastAPI REST layer; the whitelist prevents unapproved external URLs from entering the report graph.

### 6.2 Future Scope
- **Direct PDF/ArXiv ingestion** beyond web snippets for scholarly depth.
- **Semantic caching** of search/extract results to relieve free-tier TPM/TPD ceilings.
- **Claim-level fact-checking** against knowledge graphs (e.g., Wikidata).
- **Vector memory** (ChromaDB) for cross-session retrieval; **Kubernetes/Postgres** for enterprise scaling.

---

## 7. Conclusion

The Autonomous Research Assistant Crew (v1.0, frozen) provides a citation-grounded platform for academic literature review. By decoupling search, verification, and writing; forcing all output through a Human-in-the-Loop gate with credibility auditing, Reload exclusion, and Special Instructions; whitelisting only Tavily-returned URLs; grounding the Writer in retrieved snippets; and deterministically rebuilding IEEE References plus BibTeX export, the system eliminates the failure modes documented in the Session 3 baseline. The ablation progression (4/10 → 7.5/10 → 8.5/10) demonstrates that each engineering fix produced a measurable, auditable improvement — the system refuses to hallucinate, and the session artifacts prove it. The build is declared **ready to freeze for B.Tech evaluation**.

*Report generated for B.Tech Major Project evaluation — 2026.*
