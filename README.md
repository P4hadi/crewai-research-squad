# 🤖 Autonomous Research Assistant Crew

> **A production-grade, multi-agent AI platform for automated literature review generation.**

An advanced full-stack application that leverages a **5-agent hierarchical workflow** orchestrated by **CrewAI** to autonomously research, verify, and synthesize publication-ready academic literature reviews. Backed by a **FastAPI** async backend, **SQLite** persistent storage, and a **Streamlit** interactive dashboard with **human-in-the-loop (HITL)** source approval.

---

## ✨ Key Features

- 🧠 **5 Specialized AI Agents** — Planner, Searcher, Reader, Critic, Writer working sequentially
- 🔍 **Tavily AI Integration** — Managed search API bypassing all anti-bot protections (Cloudflare, rate limits)
- 👤 **Human-in-the-Loop (HITL)** — Review and approve/reject sources before final synthesis
- ⚡ **Async Backend** — Non-blocking FastAPI with async SQLAlchemy and background task execution
- 🖥️ **Interactive Dashboard** — Real-time logs, live document streaming, source approval, report download
- 🔄 **Multi-LLM Support** — Google Gemini, Groq Cloud, and Ollama (local) — switchable via `.env`
- 📅 **Temporal Accuracy** — Explicit 2026 context injection prevents LLM date hallucination
- 🗄️ **Persistent Sessions** — Full session history with SQLite database

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph Frontend["🖥️ Frontend — Streamlit"]
        A["Topic Input"] --> B["Session Manager"]
        B --> C["Real-Time Log Viewer"]
        B --> D["Source Approval UI"]
        B --> E["Report Download"]
    end

    subgraph Backend["⚙️ Backend — FastAPI"]
        F["REST API Endpoints"]
        G["Background Task Runner"]
        subgraph Pipeline["🧠 CrewAI Multi-Agent Pipeline"]
            H["🗺️ Planner"] -->|Research Plan| I["🔍 Searcher"]
            I -->|Candidate URLs| J["📖 Reader"]
            J -->|Extracted Data| K["🔬 Critic"]
        end
        L["✍️ Writer"]
    end

    subgraph Data["🗄️ Data Tier"]
        M[("SQLite Database")]
    end

    subgraph External["🌐 External Services"]
        N["Tavily AI Search API"]
        O["LLM Provider\n(Gemini / Groq / Ollama)"]
    end

    Frontend -->|HTTP REST| Backend
    F --> G
    G --> Pipeline
    K -->|Verified Dossier| D
    D -->|Approved Sources| L
    L -->|Literature Review| E
    Backend -->|SQLAlchemy Async| Data
    I -->|Search Queries| N
    J -->|Extract URLs| N
    Pipeline --> O
    L --> O
```

---

## 🔄 Workflow

```mermaid
flowchart LR
    subgraph Phase1["📚 Research Phase"]
        A["User enters\nresearch topic"] --> B["Planner decomposes\ntopic into sub-queries"]
        B --> C["Searcher executes\nTavily AI searches"]
        C --> D["Reader extracts\nfactual content"]
        D --> E["Critic verifies\nsource quality"]
    end

    subgraph HITL["👤 HITL Gate"]
        F["User reviews\n& approves sources"]
    end

    subgraph Phase2["✍️ Writing Phase"]
        G["Writer synthesizes\nliterature review"]
        H["📄 1,500+ word\nMarkdown output"]
    end

    Phase1 --> HITL --> Phase2
    G --> H
```

---

## 📂 Repository Structure

```
crewai_research_crew/
├── .env                        # API keys & LLM provider configuration
├── .env.example                # Configuration template
├── requirements.txt            # Python dependencies
├── main.py                     # CLI entry point (standalone mode)
│
├── backend/                    # 🔧 FastAPI Application
│   ├── main.py                 # REST API, session management, background tasks
│   ├── crew.py                 # 2-phase CrewAI pipeline with HITL gate
│   ├── database.py             # Sync SQLAlchemy models
│   ├── database_async.py       # Async SQLAlchemy models (aiosqlite)
│   ├── models.py               # Pydantic request/response schemas
│   ├── config/
│   │   ├── agents.yaml         # Agent prompts (role, goal, backstory)
│   │   └── tasks.yaml          # Task prompts (description, expected output)
│   ├── agents/
│   │   └── crew_agents.py      # 5 agent definitions + LLM factory
│   ├── tasks/
│   │   └── crew_tasks.py       # Task factory with context chaining
│   └── tools/
│       └── search_tools.py     # Tavily AI search & extraction tools
│
├── frontend/                   # 🖥️ Streamlit Dashboard
│   └── app.py                  # Interactive UI with logs, approval, download
│
├── src/                        # 🖥️ CLI-Mode Pipeline
│   ├── crew.py                 # 3-agent sequential pipeline
│   ├── agents/                 # Agent definitions (Researcher, Writer, Editor)
│   ├── tasks/                  # Task definitions with context chaining
│   └── tools/                  # DuckDuckGo search + ScrapeWebsiteTool
│
├── config/                     # CLI-mode agent/task YAML configs
│   ├── agents.yaml
│   └── tasks.yaml
│
└── output/                     # Generated literature reviews & logs
```

---

## 🛠️ Tech Stack

| Category              | Technology                           | Purpose                                     |
|-----------------------|--------------------------------------|---------------------------------------------|
| Agent Framework       | CrewAI ≥ 0.86.0                      | Multi-agent orchestration                   |
| LLM Abstraction       | LiteLLM ≥ 1.50.0                    | Unified multi-provider LLM interface        |
| Backend               | FastAPI ≥ 0.112.0 + Uvicorn          | Async REST API                              |
| Database              | SQLite + SQLAlchemy + aiosqlite      | Persistent async session management         |
| Frontend              | Streamlit ≥ 1.38.0                   | Interactive research dashboard              |
| Search API            | Tavily AI                            | Anti-bot-proof web search & extraction      |
| Validation            | Pydantic ≥ 2.8.0                     | Request/response schema validation          |
| Config                | PyYAML + python-dotenv               | YAML prompts + environment management       |
| Language              | Python 3.10+                         | Core runtime                                |

---

## 🚀 Getting Started

### Prerequisites

- **Python 3.10+** installed
- **Tavily API Key** — Get one free at [app.tavily.com](https://app.tavily.com)
- **LLM Provider** — Choose one:
  - ☁️ **Google Gemini** (free tier) — Get API key at [aistudio.google.com](https://aistudio.google.com)
  - ☁️ **Groq Cloud** (free tier) — Get API key at [console.groq.com](https://console.groq.com)
  - 🖥️ **Ollama** (local, free) — Install from [ollama.ai](https://ollama.ai)

### 1. Clone & Setup Environment

```bash
git clone <repository-url>
cd crewai_research_crew
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux/macOS
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your keys:

```env
# LLM Provider Selection: 'ollama', 'groq', or 'gemini'
LLM_PROVIDER=gemini

# Google Gemini (Cloud)
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini/gemini-3.8-flash

# Groq Cloud
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=groq/openai/gpt-oss-20b

# Ollama (Local)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=ollama/llama3.1

# Tavily AI Search API
TAVILY_API_KEY=your_tavily_api_key_here

# Database
DATABASE_URL=sqlite:///./research.db
ASYNC_DATABASE_URL=sqlite+aiosqlite:///./research.db
```

### 3. Run — Full-Stack Mode (Recommended)

Launch backend and frontend in **two separate terminals**:

**Terminal 1 — Backend:**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 — Frontend:**
```bash
streamlit run frontend/app.py
```

Then open the Streamlit dashboard (default: `http://localhost:8501`), enter a research topic, and watch the agents work in real time.

### 4. Run — CLI Mode (Standalone)

For quick command-line research without the web UI:

```bash
python main.py "Quantum Computing Trends 2026"
```

---

## 🔌 API Endpoints

| Method | Endpoint                           | Description                                |
|--------|------------------------------------|--------------------------------------------|
| POST   | `/sessions`                        | Create session & start research phase       |
| GET    | `/sessions`                        | List all sessions                           |
| GET    | `/sessions/{id}`                   | Get session status                          |
| GET    | `/sessions/{id}/sources`           | Get discovered sources                      |
| POST   | `/sessions/{id}/approve`           | Approve sources & trigger writing phase      |

---

## 🧠 Agent Roles

| Agent      | Role                                      | Tools                | Function                              |
|------------|-------------------------------------------|----------------------|---------------------------------------|
| 🗺️ Planner | Research Strategist & Planning Architect   | —                    | Decomposes topic into sub-queries      |
| 🔍 Searcher | Information Discovery Specialist          | Tavily AI Search     | Executes targeted web searches         |
| 📖 Reader  | Document Parser & Extraction Analyst       | Tavily AI Scraper    | Extracts factual content from URLs     |
| 🔬 Critic  | Editorial Critic & Source Verifier         | —                    | Validates source credibility           |
| ✍️ Writer  | Academic Fellow & Lead Technical Author    | —                    | Synthesizes literature review          |

---

## 📊 Session Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending : User creates session
    Pending --> AwaitingApproval : Research phase completes
    AwaitingApproval --> Writing : User approves sources
    Writing --> Completed : Literature review generated
    Writing --> Failed : Error during synthesis
    Completed --> [*]
    Failed --> [*]
```

---

## 📄 Sample Output

The system generates structured, citation-rich literature reviews in Markdown:

```
📝 Title
📋 Abstract
📖 Introduction
🕰️ Historical Context
🔬 Deep Technical Analysis (partitioned by sub-topics)
📊 Comparative Evaluation
🏭 Industry Implications
⚠️ Challenges & Strategic Roadmap
📚 References (with live URLs)
```

Outputs are saved to `output/session_<id>.md` and are downloadable from the Streamlit dashboard.

---

## ⚙️ Configuration

### Agent & Task Prompts

Agent behaviors and task instructions are fully configurable via YAML files:

- `backend/config/agents.yaml` — Agent role, goal, backstory
- `backend/config/tasks.yaml` — Task descriptions and expected outputs

All prompts use `{topic}` template variables, automatically populated at runtime.

### LLM Provider Switching

Change the LLM provider by updating `LLM_PROVIDER` in `.env`:

```env
LLM_PROVIDER=gemini   # or 'groq' or 'ollama'
```

No code changes required — the singleton LLM factory handles provider resolution automatically.

---

## 📜 License

This project was developed as a **B.Tech Major Project** in Artificial Intelligence & Machine Learning.

**Developer:** P4hadi  
**Year:** 2026
