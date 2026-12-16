# Autonomous Research Assistant Crew 🚀

A production-grade, full-stack, multi-agent AI research assistant built with **CrewAI**, **FastAPI**, **Streamlit**, and **SQLite**. It automates multi-source web research, human-in-the-loop (HITL) source verification, custom prompt guidance, academic literature review generation, and BibTeX citation export — grounded in live 2026 web intelligence with a strict URL whitelist that blocks hallucinated DOIs.

> **v1.0 — Frozen production build.** See `BTech_Project_Report.md` for the Sessions 3 → 4 → 5 ablation evaluation.

---

## 🌟 Key Features

- **Multi-Agent Sequential Pipeline:** 5 specialized CrewAI agents (Planner, Searcher, Deep Parser/Reader, Editorial Critic, Academic Writer) operating in strict sequence across two phases.
- **Human-in-the-Loop (HITL) Source Approval:** Research halts at `AWAITING_APPROVAL`; the user reviews sources with **Credibility Badges** (`🎓` Academic/Gov, `🏛️` Trusted Publishers, `🌐` Wikipedia) before any synthesis begins.
- **Reload Sources with Domain/URL Exclusion:** Reject the current result set and re-run; rejected URLs/domains are blacklisted via `EXCLUDED_SEARCH_URLS` / `EXCLUDED_SEARCH_DOMAINS` so Tavily returns fresh sources.
- **Special Instructions Injection:** A free-text prompt area in the HITL screen is injected verbatim into the Writer agent's prompt to steer regional focus, tone, or emphasis.
- **Strict Tavily URL Whitelisting:** Only URLs literally returned by Tavily (recorded in `VERIFIED_SEARCH_SOURCES`) can enter the `sources` table. LLM-invented URLs — including fake `doi.org` links — are dropped at parse time.
- **250-char Snippet Grounding:** Each verified source carries a compact Tavily snippet passed to the Writer, so every metric (percentages, counts) traces to retrieved text instead of model invention.
- **3-Tier Hybrid Web Scraper:**
  - **Tier 1:** Tavily AI Search (advanced, max 10 results, exclusion-aware)
  - **Tier 2:** Tavily Extract API (fast markdown extraction)
  - **Tier 3:** Apify `website-content-crawler` fallback (anti-bot / JS crawl)
- **Deterministic IEEE References + BibTeX Export:** Python post-processing strips any hallucinated References block, rebuilds a clean numbered `## References` from approved sources, and generates a matching `.bib` file.
- **DB Single Source of Truth:** The final report is persisted to the SQLite `sessions.final_report` column and rendered from the API — never dependent on a local file path across Docker containers.
- **Persistent Execution Timer:** Live elapsed/completion timer (`⏱️ Completed in: 04m 58s`) plus expandable execution logs in the UI.

---

## 🏗️ Complete File Architecture

```text
crewai_research_crew/
├── backend/                    # 🔧 FastAPI Application & Multi-Agent Core
│   ├── main.py                 # REST API endpoints, DB session management, background tasks, whitelist parsing, post-processing
│   ├── crew.py                 # 2-phase CrewAI pipeline runner with HITL gate (max_rpm=2)
│   ├── database_async.py       # Async SQLAlchemy models (sessions, sources, articles) & auto-migration
│   ├── models.py               # Pydantic request/response validation schemas
│   ├── config/
│   │   ├── agents.yaml         # Agent prompts (role, goal, backstory)
│   │   ├── tasks.yaml          # Task prompts (planning, search, reading, critic)
│   │   └── report_writing.yaml # Dedicated writing task: citation-coverage & table rules, 900-1200w target
│   ├── agents/
│   │   └── crew_agents.py      # LLM factory (Groq/Gemini/Ollama) + 5 agent initializers; num_retries=3
│   ├── tasks/
│   │   └── crew_tasks.py       # Task factories with inter-task context chaining
│   └── tools/
│       └── search_tools.py     # Tavily search/extract + Apify fallback; 2,200-char cap; VERIFIED_SEARCH_SOURCES registry
│
├── frontend/                   # 🖥️ Streamlit Interactive Dashboard
│   └── app.py                  # Dark-mode UI, session history, credibility badges, special instructions, timer, dual downloads (.md & .bib); renders from API final_report
│
├── output/                     # 📄 Generated Literature Reviews, BibTeX files & execution logs
│   ├── session_<id>.md         # Generated markdown reviews
│   ├── session_<id>.bib        # Generated BibTeX citation files
│   └── crew_execution.log      # Detailed runtime logs
│
├── paper/                      # 📝 Springer LNCS paper (LaTeX + Markdown mirror)
│   ├── Springer_Research_Paper.tex
│   └── Springer_Research_Paper.md
│
├── .env                        # Local environment configuration & API keys (gitignored)
├── .env.example                # Environment template file
├── .gitignore                  # Git exclusion rules (venv, db, output logs)
├── BTech_Project_Report.md     # Comprehensive B.Tech major project evaluation report
├── Dockerfile                  # Container definition for unified deployment
├── docker-compose.yml          # Multi-container orchestration (FastAPI + Streamlit with persistent volumes)
├── README.md                   # Project documentation & setup guide
├── requirements.txt            # Python dependencies
└── research.db                 # SQLite database storage (persisted via volume)
```

---

## 🛠️ Tech Stack (Frozen v1.0)

| Category | Technology | Purpose |
|---|---|---|
| **Agent Framework** | CrewAI (≥ 0.86.0, sequential process) | 5-agent Planner → Searcher → Reader → Critic → Writer orchestration, split into research/writing phases |
| **LLM (production)** | Groq Cloud API — `groq/openai/gpt-oss-20b` | `max_tokens=4096`, `temperature=0.3`, `num_retries=3`; Crew-level `max_rpm=2` pacing; Tavily output capped at 2,200 chars to respect the 8,000 TPM free-tier ceiling |
| **LLM Abstraction** | LiteLLM | Unified multi-provider interface (Groq primary; Gemini/Ollama retained as fallbacks) |
| **Backend** | FastAPI + Uvicorn | Async REST API with background task queue |
| **Database** | SQLite + SQLAlchemy + aiosqlite | Async persistence; `sessions.final_report` is the single source of truth for rendered reports |
| **Frontend** | Streamlit | Interactive dashboard: HITL approval, credibility badges, special instructions, execution timer, `.md`/`.bib` downloads |
| **Web Retrieval** | Tavily AI + Apify SDK | Hybrid 3-tier anti-bot-proof search & scraping with output truncation |
| **Validation** | Pydantic | Schema validation for API payloads |
| **Deployment** | Docker Compose | `backend` + `frontend` services with `./research.db` and `./output` volumes |

---

## 🚀 Setup & Installation

### 1. Prerequisites

- Python 3.10 or higher (local mode) **or** Docker Desktop (recommended)
- Tavily API Key ([app.tavily.com](https://app.tavily.com))
- Groq API Key ([console.groq.com](https://console.groq.com))
- (Optional) Apify API Token for Tier-3 crawling fallback ([apify.com](https://apify.com))

### 2. Clone & Setup Virtual Environment

```bash
git clone https://github.com/P4hadi/crewai_research_crew.git
cd crewai_research_crew

python -m venv venv
venv\Scripts\activate      # On Windows
# source venv/bin/activate # On Linux/macOS

pip install -r requirements.txt
```

### 3. Environment Configuration

Copy `.env.example` to `.env` and fill in your keys:

```env
# Selected Provider: 'groq', 'gemini', or 'ollama'
LLM_PROVIDER=groq

# Groq Configuration (frozen v1.0 production model)
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=groq/openai/gpt-oss-20b

# Web Retrieval Keys
TAVILY_API_KEY=your_tavily_api_key_here
APIFY_API_TOKEN=your_apify_api_token_here

# Database Configuration
ASYNC_DATABASE_URL=sqlite+aiosqlite:///./research.db
```

---

## 💻 Running the Application

### Option A: Docker Compose (Recommended)

```bash
# Build and start both services in the background
docker compose up --build -d

# View logs
docker compose logs -f

# Stop and remove containers (data in research.db / output/ persists on disk)
docker compose down
```

- Dashboard: `http://localhost:8501`
- Backend API: `http://localhost:8000`
- `research.db` and `output/` are persisted via host volumes.

### Option B: Local Multi-Terminal Mode

**Terminal 1 — FastAPI Backend:**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 — Streamlit Frontend:**
```bash
streamlit run frontend/app.py
```

Open your browser at `http://localhost:8501`.

### 🔄 Fresh DB Reset (clean slate)

```bash
# Stop containers first
docker compose down

# Delete the old database and recreate an empty file
rm research.db
touch research.db

# Restart — init_db() auto-creates sessions/sources/articles tables on startup
docker compose up --build -d
```

On Windows (PowerShell):

```powershell
docker compose down
Remove-Item research.db
New-Item research.db -ItemType File
docker compose up --build -d
```

---

## 🔌 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/sessions` | Create session & start research phase |
| `GET` | `/sessions` | List all research sessions |
| `GET` | `/sessions/{id}` | Get session status, timer data, and `final_report` |
| `GET` | `/sessions/{id}/sources` | Get discovered sources with authority tags |
| `POST` | `/sessions/{id}/approve` | Approve sources, inject special instructions & trigger writing |
| `POST` | `/sessions/{id}/reload` | Reject sources & re-run search with domain/URL exclusions |

---

## 📜 License

Developed as a B.Tech Major Project in Artificial Intelligence & Machine Learning (2026).
**Developer:** P4hadi
