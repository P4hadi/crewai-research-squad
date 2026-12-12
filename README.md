# Autonomous Research Assistant Crew 🚀

A production-grade, multi-agent AI research assistant built with **CrewAI**, **FastAPI**, **Streamlit**, and **SQLite**. It automates multi-source web research, human-in-the-loop (HITL) source verification, and academic literature review generation grounded in live web intelligence.

---

## 🌟 Key Features

- **Multi-Agent Sequential Pipeline:** 5 specialized agents (Planner, Searcher, Reader, Critic, Writer) operating in harmony.
- **Human-in-the-Loop (HITL) Source Approval:** Interactive source selection before synthesizing final reports, including a **Reload / Search Different Sources** feature with dynamic URL exclusion.
- **3-Tier Hybrid Web Scraper:** 
  - **Tier 1:** Tavily AI Search (Advanced depth)
  - **Tier 2:** Tavily Extract API (Fast path)
  - **Tier 3:** Apify `website-content-crawler` fallback (Anti-bot / JS browser crawl)
- **Deterministic References & IEEE Citations:** Guaranteed hallucination-free `## References` generated via Python registry post-processing using strict `[1]`, `[2]` IEEE bracket notation.
- **Multi-LLM Support:** Native support for **Google Gemini**, **Groq**, and local **Ollama** models via LiteLLM abstraction.
- **Persistent Progress & Timers:** Live session state tracking, execution timers, and log expanders in the UI.

---

## 🏗️ System Architecture

```
User -> Streamlit UI -> FastAPI Backend (Async REST)
                           |
                           v
                     CrewAI Pipeline
   +------------+    +------------+    +------------+
   |  Planner   | -> |  Searcher  | -> |   Reader   |
   +------------+    +------------+    +------------+
                                             |
                                             v
   +------------+    +------------+    +------------+
   |   Writer   | <- | HITL Gate  | <- |   Critic   |
   +------------+    +------------+    +------------+
         |                 ^
         v                 |
  Markdown Report    Source Verification
```

---

## 🛠️ Tech Stack

- **Framework:** CrewAI, LiteLLM
- **Backend:** FastAPI, Async SQLAlchemy, SQLite (`aiosqlite`)
- **Frontend:** Streamlit (Dark Mode Dashboard)
- **Web Retrieval:** Tavily AI, Apify SDK
- **Language:** Python 3.10+

---

## 🚀 Setup & Installation

### 1. Prerequisites

- Python 3.10 or higher
- Tavily API Key ([app.tavily.com](https://app.tavily.com))
- (Optional) Apify API Token for deep-crawling fallback ([apify.com](https://apify.com))
- LLM Provider: Google Gemini API key, Groq API key, or a running local Ollama instance (`ollama serve`).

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

Copy `.env.example` to `.env` and fill in your settings:

```env
# Selected Provider: 'groq', 'gemini', or 'ollama'
LLM_PROVIDER=groq

# Groq Configuration
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=groq/llama-3.3-70b-versatile

# Gemini Configuration
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini/gemini-2.5-flash

# Ollama Configuration (Local)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=ollama/llama3.1

# Web Retrieval Keys
TAVILY_API_KEY=your_tavily_api_key_here
APIFY_API_TOKEN=your_apify_api_token_here

# Database Configuration
DATABASE_URL=sqlite:///./research.db
ASYNC_DATABASE_URL=sqlite+aiosqlite:///./research.db
```

---

## 💻 Running the Application

Launch the backend and frontend in separate terminals:

### Terminal 1: FastAPI Backend
```bash
uvicorn backend.main:app --reload --port 8000
```

### Terminal 2: Streamlit Frontend
```bash
streamlit run frontend/app.py
```

Open your browser at `http://localhost:8501` to start a research session.

---

## 🐳 Running with Docker

You can run the full application stack (FastAPI + Streamlit) using Docker Compose:

```bash
docker-compose up --build
```

- The dashboard will be available at `http://localhost:8501`.
- The `output/` directory and `research.db` are persisted in your local workspace via volumes.

---

## 📸 Screenshots & UI Preview

*(Place your Streamlit dashboard screenshots here)*

- **Research Phase & Source Discovery:**  
  `![Source Selection](docs/screenshots/source_approval.png)`
- **Generated Report:**  
  `![Generated Report](docs/screenshots/report_preview.png)`

---

## 📜 License

Developed as a B.Tech Major Project in Artificial Intelligence & Machine Learning (2026).
