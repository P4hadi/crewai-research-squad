# Architecture & Implementation Plan: Autonomous Research Assistant Crew (Refined Full-Stack Structure)

## 1. System Overview
The **Autonomous Research Assistant Crew** is a production-grade full-stack AI platform designed as a final-year B.Tech major project in AI & ML. It elevates the existing CrewAI research script into an asynchronous, database-backed, agentic workflow featuring multi-role coordination, a critic loop for source verification, a human-in-the-loop (HITL) approval gate, a FastAPI backend, and an interactive Streamlit frontend housed in separate directories.

---

## 2. Updated Directory Structure (`frontend/` and `backend/`)
```text
crewai_research_crew/
├── .env.example
├── requirements.txt
├── README.md
├── major_project_architecture.md
├── claude_progress_report.md
├── backend/
│   ├── main.py                  # FastAPI application entry point
│   ├── database.py              # SQLAlchemy DB engine, session factory, and base models
│   ├── models.py                # Pydantic request/response validation schemas
│   ├── crew.py                  # Orchestration pipeline (Planner, Searcher, Reader, Critic, Writer)
│   ├── config/
│   │   ├── agents.yaml          # Prompt configurations for all 5 agents
│   │   └── tasks.yaml           # Prompt configurations for tasks
│   ├── agents/
│   │   ├── __init__.py
│   │   └── crew_agents.py       # 5 specialized agent definitions and LLM wrappers
│   ├── tasks/
│   │   ├── __init__.py
│   │   └── crew_tasks.py        # CrewAI task definitions with critic loop & HITL checkpoints
│   └── tools/
│       ├── __init__.py
│       └── search_tools.py      # Search, scraping, and evaluation tools
└── frontend/
    └── app.py                   # Streamlit interactive frontend dashboard
```

---

## 3. Updated 5-Agent Architecture
1. **Planner Agent**: Decomposes the user's research topic into structured sub-questions, search queries, and angle checklists.
2. **Searcher Agent**: Executes targeted web searches via DuckDuckGo and custom tools to gather candidate URLs and snippets.
3. **Reader Agent**: Scrapes and extracts raw text from candidate URLs, parsing key factual claims and bibliographic metadata.
4. **Critic Agent (Critic Loop)**: Evaluates extracted sources for credibility, factual consistency, and relevance; automatically discards weak, low-quality, or unverified sources.
5. **Writer Agent**: Synthesizes verified sources and the Planner's outline into a comprehensive, publication-ready literature review with proper citations.

---

## 4. Technology Stack & Database Schema
- **Backend**: FastAPI (Python 3.10+), Pydantic v2, Uvicorn, CrewAI, SQLAlchemy.
- **Database**: SQLite (`backend/research.db`).
- **Frontend**: Streamlit interactive dashboard (`frontend/app.py`).
- **Data Models (SQLite / SQLAlchemy)**:
  - `sessions`: `id`, `user_id`, `topic`, `status` (`pending`, `awaiting_approval`, `writing`, `completed`, `failed`), `created_at`, `updated_at`.
  - `sources`: `id`, `session_id`, `title`, `url`, `snippet`, `credibility_score`, `status` (`approved`, `rejected`), `created_at`.
  - `articles`: `id`, `session_id`, `title`, `content_markdown`, `word_count`, `created_at`.
