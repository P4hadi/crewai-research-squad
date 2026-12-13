# Autonomous Research Assistant Crew 🚀

A production-grade, full-stack, multi-agent AI research assistant built with **CrewAI**, **FastAPI**, **Streamlit**, and **SQLite**. It automates multi-source web research, human-in-the-loop (HITL) source verification with authority auditing, custom prompt guidance, academic literature review generation, and BibTeX citation export grounded in live 2026 web intelligence.

---

## 🌟 Key Features

- **Multi-Agent Sequential Pipeline:** 5 specialized agents (Planner, Searcher, Reader, Critic, Writer) operating in harmony.
- **Human-in-the-Loop (HITL) Source Approval:** Interactive source selection with **Credibility Badges** (`🎓` Academic/Gov, `🏛️` Trusted Publishers, `🌐` Reference) before synthesizing final reports.
- **Dynamic Special Instructions:** Custom prompt text area in the HITL screen to steer the Writer agent toward specific regional focuses, market angles, or analytical tones.
- **Reload & Exclude Sources:** Ability to reject current search results and trigger a re-search that automatically blacklists rejected domains/URLs.
- **3-Tier Hybrid Web Scraper:** 
  - **Tier 1:** Tavily AI Search (Advanced semantic depth)
  - **Tier 2:** Tavily Extract API (Fast markdown extraction path)
  - **Tier 3:** Apify `website-content-crawler` fallback (Anti-bot / JS browser crawl)
- **Deterministic References & IEEE Citations:** Guaranteed hallucination-free `## References` generated via Python registry post-processing using strict `[1]`, `[2]` IEEE bracket notation.
- **BibTeX Export (`.bib`):** Automatically generates and exports LaTeX-ready bibliography files alongside markdown reports.
- **Multi-LLM Support:** Native support for **Groq Cloud**, **Google Gemini**, and local **Ollama** models via LiteLLM abstraction.
- **Persistent Progress & Timers:** Live session state tracking, execution timers, and log expanders in the UI.

---

## 🏗️ Complete File Architecture

```text
crewai_research_crew/
├── backend/                    # 🔧 FastAPI Application & Multi-Agent Core
│   ├── main.py                 # REST API endpoints, DB session management, background tasks, post-processing
│   ├── crew.py                 # 2-phase CrewAI pipeline runner with HITL gate
│   ├── database_async.py       # Async SQLAlchemy models (sessions, sources, articles) & auto-migration
│   ├── models.py               # Pydantic request/response validation schemas
│   ├── config/
│   │   ├── agents.yaml         # Agent prompts (role, goal, backstory)
│   │   ├── tasks.yaml          # Task prompts (planning, search, reading, critic)
│   │   └── report_writing.yaml # Dedicated high-density writing task config with 900-1200w target
│   ├── agents/
│   │   └── crew_agents.py      # LLM factory (Groq, Gemini, Ollama) + 5 agent initializers
│   ├── tasks/
│   │   └── crew_tasks.py       # Task factories with inter-task context chaining
│   └── tools/
│       └── search_tools.py     # Tavily AI search/extract + Apify fallback + exclusion sets
│
├── frontend/                   # 🖥️ Streamlit Interactive Dashboard
│   └── app.py                  # Dark-mode SaaS UI, session history sidebar, credibility badges, special instructions, dual downloads (.md & .bib)
│
├── output/                     # 📄 Generated Literature Reviews, BibTeX files & execution logs
│   ├── session_<id>.md         # Generated markdown reviews
│   ├── session_<id>.bib        # Generated BibTeX citation files
│   └── crew_execution.log      # Detailed runtime logs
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

## 🛠️ Tech Stack

| Category | Technology | Purpose |
|---|---|---|
| **Agent Framework** | CrewAI (≥ 0.86.0) | Multi-agent sequential orchestration |
| **LLM Abstraction** | LiteLLM (≥ 1.50.0) | Unified multi-provider LLM interface |
| **Backend** | FastAPI (≥ 0.112.0) + Uvicorn | Async REST API with background task queue |
| **Database** | SQLite + SQLAlchemy + aiosqlite | Persistent async session management |
| **Frontend** | Streamlit (≥ 1.38.0) | Interactive research dashboard |
| **Web Retrieval** | Tavily AI + Apify SDK | Hybrid anti-bot-proof web search & scraping |
| **Validation** | Pydantic (≥ 2.8.0) | Schema validation |

---

## 🚀 Setup & Installation

### 1. Prerequisites

- Python 3.10 or higher
- Tavily API Key ([app.tavily.com](https://app.tavily.com))
- Groq API Key ([console.groq.com](https://console.groq.com)) or Gemini API Key
- (Optional) Apify API Token for deep-crawling fallback ([apify.com](https://apify.com))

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

# Groq Configuration (Recommended)
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=groq/llama-3.3-70b-versatile

# Web Retrieval Keys
TAVILY_API_KEY=your_tavily_api_key_here
APIFY_API_TOKEN=your_apify_api_token_here

# Database Configuration
DATABASE_URL=sqlite:///./research.db
ASYNC_DATABASE_URL=sqlite+aiosqlite:///./research.db
```

---

## 💻 Running the Application

### Option A: Local Multi-Terminal Mode

**Terminal 1 — FastAPI Backend:**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 — Streamlit Frontend:**
```bash
streamlit run frontend/app.py
```

Open your browser at `http://localhost:8501`.

### Option B: Docker Compose (Recommended for Evaluation)

Run the entire application stack with a single command:
```bash
docker-compose up --build
```
- The dashboard will be available at `http://localhost:8501`.
- Database (`research.db`) and outputs (`output/`) are persisted locally via volumes.

---

## 🔌 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/sessions` | Create session & start research phase |
| `GET` | `/sessions` | List all research sessions |
| `GET` | `/sessions/{id}` | Get session status & timer data |
| `GET` | `/sessions/{id}/sources` | Get discovered sources with authority tags |
| `POST` | `/sessions/{id}/approve` | Approve sources, inject special instructions & trigger writing |
| `POST` | `/sessions/{id}/reload` | Reject sources & re-run search with domain exclusions |

---

## 📜 License

Developed as a B.Tech Major Project in Artificial Intelligence & Machine Learning (2026).  
**Developer:** P4hadi
