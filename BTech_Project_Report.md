# B.Tech Major Project Report

## Autonomous Research Assistant Crew: A Multi-Agent AI System for Automated Literature Review Generation

---

| **Field**            | **Detail**                                                                 |
|----------------------|----------------------------------------------------------------------------|
| **Project Title**    | Autonomous Research Assistant Crew                                         |
| **Degree**           | Bachelor of Technology (B.Tech) — Artificial Intelligence & Machine Learning |
| **Lead Developer**   | P4hadi                                                                     |
| **Academic Year**    | 2026                                                                       |
| **Date of Submission** | November 17, 2026                                                       |

---

## Table of Contents

1. [Abstract](#1-abstract)
2. [Introduction](#2-introduction)
3. [Problem Statement](#3-problem-statement)
4. [Objectives](#4-objectives)
5. [Literature Survey](#5-literature-survey)
6. [System Architecture](#6-system-architecture)
7. [Technology Stack](#7-technology-stack)
8. [Module-Level Design](#8-module-level-design)
9. [Multi-Agent Pipeline Design](#9-multi-agent-pipeline-design)
10. [Database Schema](#10-database-schema)
11. [API Design](#11-api-design)
12. [Frontend Design](#12-frontend-design)
13. [Implementation Details](#13-implementation-details)
14. [Challenges Faced & Solutions](#14-challenges-faced--solutions)
15. [Testing & Validation](#15-testing--validation)
16. [Results & Output](#16-results--output)
17. [Future Scope](#17-future-scope)
18. [Conclusion](#18-conclusion)
19. [References](#19-references)

---

## 1. Abstract

The **Autonomous Research Assistant Crew** is a production-grade, full-stack AI platform that automates the end-to-end process of technical literature review generation. The system employs a multi-agent hierarchical workflow orchestrated by the CrewAI framework, where five specialized autonomous agents — Planner, Searcher, Reader, Critic, and Writer — collaborate sequentially to decompose research topics, retrieve authoritative web sources, extract and validate factual data, and synthesize publication-ready academic documents.

The platform is architected as a decoupled full-stack application featuring a **FastAPI** asynchronous backend for orchestration and session management, an **SQLite** database via **SQLAlchemy** for persistent research state, and a **Streamlit** interactive dashboard providing real-time monitoring, human-in-the-loop (HITL) source approval, and report downloading. The system supports multiple LLM providers — **Google Gemini**, **Groq Cloud**, and **Ollama (local)** — and leverages the **Tavily AI** managed search API for reliable, anti-bot-proof web retrieval.

This project demonstrates that specialized, autonomous AI agents — when combined with reliable data retrieval infrastructure, rigorous source verification, and structured orchestration — can effectively address the hallucination problem inherent in general-purpose LLMs, producing research outputs with unprecedented speed and accuracy.

---

## 2. Introduction

The modern research landscape is characterized by an overwhelming volume of web content, academic publications, and technical documentation. Researchers face a persistent challenge: the sheer scale of available information makes comprehensive literature reviews time-consuming, while static AI models frequently hallucinate facts, fabricate citations, and produce temporally inaccurate content when dealing with real-time or technical data.

This project was conceived to address these fundamental limitations by designing a system that does not merely summarize existing knowledge but can **actively, autonomously, and reliably** perform deep research, synthesize verified findings, and produce academic-quality literature reviews without hallucinating data. By leveraging the emerging paradigm of **agentic AI** — where multiple specialized agents collaborate on complex cognitive tasks — the system divides the research workflow into discrete, verifiable stages with built-in quality control mechanisms.

The Autonomous Research Assistant Crew represents a practical application of multi-agent systems theory to real-world academic productivity, demonstrating that the orchestration of purpose-built AI agents can exceed the capabilities of monolithic LLM approaches for structured knowledge synthesis tasks.

---

## 3. Problem Statement

General-purpose Large Language Models (LLMs), while powerful for conversational tasks, suffer from critical limitations when applied to rigorous research workflows:

1. **Hallucination of Facts & Citations**: LLMs frequently generate plausible-sounding but fabricated references, statistics, and quotations that do not exist in any verifiable source.
2. **Temporal Inaccuracy**: Models trained on historical data habitually reference outdated timeframes, producing content anchored to their training cut-off date rather than the current year.
3. **Lack of Real-Time Data Access**: Static models cannot access the live web, rendering them unable to retrieve current statistics, recent publications, or up-to-date technical benchmarks.
4. **No Source Verification Pipeline**: Single-model systems provide no mechanism for independently verifying the credibility, relevance, or accuracy of the information they produce.
5. **Anti-Bot Barriers**: Modern websites deploy sophisticated anti-bot protections (Cloudflare, rate limiting, CAPTCHAs) that render naive web scraping approaches unreliable at scale.

The project aims to solve these problems through a multi-agent pipeline with separation of concerns, real-time web retrieval via managed APIs, and a human-in-the-loop approval gate for source verification.

---

## 4. Objectives

1. Design and implement a **multi-agent AI system** where each agent has a clearly defined role, expertise, and set of tools.
2. Build a **5-agent sequential pipeline** (Planner → Searcher → Reader → Critic → Writer) with strict context passing between stages.
3. Integrate a **managed search and extraction API** (Tavily AI) to bypass anti-bot protections and obtain reliable, real-time web data.
4. Implement a **human-in-the-loop (HITL) source approval gate** where users can review, approve, or reject research sources before final synthesis.
5. Develop an **asynchronous backend** using FastAPI with database-backed session management for production stability.
6. Create an **interactive Streamlit dashboard** for real-time monitoring, source approval, and report downloading.
7. Support **multi-provider LLM flexibility** — Google Gemini, Groq, and Ollama — configurable via environment variables.
8. Enforce **temporal accuracy** through explicit 2026 context injection across all agent prompts.

---

## 5. Literature Survey

| **Domain**                     | **Key Works / Technologies**                                                     | **Relevance to Project**                                |
|--------------------------------|---------------------------------------------------------------------------------|---------------------------------------------------------|
| Multi-Agent Systems            | CrewAI Framework, AutoGen (Microsoft), LangGraph                                 | Foundation for agent orchestration and task delegation   |
| LLM Orchestration              | LangChain, LiteLLM, CrewAI Process Models                                       | Unified interface for multi-provider LLM management     |
| Retrieval-Augmented Generation | RAG (Lewis et al., 2020), Tavily AI Search API                                   | Real-time knowledge grounding to reduce hallucination   |
| Autonomous Agents              | ReAct (Yao et al., 2022), Reflexion, Tool-Augmented LLMs                         | Agent reasoning and tool-use paradigm                   |
| Asynchronous Web Frameworks    | FastAPI, Uvicorn, Starlette                                                      | High-performance async backend architecture             |
| Human-in-the-Loop AI           | HITL Design Patterns, Active Learning Loops                                      | Quality control via human oversight in agent pipelines   |
| Anti-Bot Bypass Strategies     | Managed Search APIs (Tavily, SerpAPI), Headless Browsers (Playwright)             | Reliable data retrieval from protected web sources      |

---

## 6. System Architecture

The system follows a **three-tier decoupled architecture**:

```
┌─────────────────────────────────────────────────────────────────────┐
│                     PRESENTATION TIER                               │
│                   Streamlit Dashboard (frontend/app.py)              │
│    ┌──────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐ │
│    │ Topic    │  │ Real-Time    │  │ Source       │  │ Download  │ │
│    │ Input    │  │ Log Viewer   │  │ Approval     │  │ Reports   │ │
│    └──────────┘  └──────────────┘  └──────────────┘  └───────────┘ │
└─────────────────────────────┬───────────────────────────────────────┘
                              │ HTTP REST API
┌─────────────────────────────▼───────────────────────────────────────┐
│                     APPLICATION TIER                                │
│                   FastAPI Backend (backend/main.py)                  │
│    ┌──────────────────────────────────────────────────────────────┐ │
│    │             CrewAI Multi-Agent Pipeline                      │ │
│    │  ┌─────────┐ ┌──────────┐ ┌────────┐ ┌───────┐ ┌────────┐  │ │
│    │  │ Planner │→│ Searcher │→│ Reader │→│ Critic│→│ Writer │  │ │
│    │  └─────────┘ └──────────┘ └────────┘ └───────┘ └────────┘  │ │
│    └──────────────────────────────────────────────────────────────┘ │
│    ┌──────────────┐  ┌──────────────┐  ┌───────────────────────┐   │
│    │ Session Mgmt │  │ Background   │  │ Source Parser &       │   │
│    │ (CRUD API)   │  │ Task Runner  │  │ Dossier Extractor     │   │
│    └──────────────┘  └──────────────┘  └───────────────────────┘   │
└─────────────────────────────┬───────────────────────────────────────┘
                              │ SQLAlchemy (Async)
┌─────────────────────────────▼───────────────────────────────────────┐
│                      DATA TIER                                      │
│                   SQLite Database (research.db)                      │
│    ┌──────────┐  ┌──────────┐  ┌──────────┐                        │
│    │ sessions │  │ sources  │  │ articles │                        │
│    └──────────┘  └──────────┘  └──────────┘                        │
└─────────────────────────────────────────────────────────────────────┘
                              │
┌─────────────────────────────▼───────────────────────────────────────┐
│                   EXTERNAL SERVICES                                 │
│    ┌──────────────┐  ┌──────────────┐  ┌───────────────────────┐   │
│    │ Tavily AI    │  │ Google       │  │ Groq Cloud /          │   │
│    │ Search API   │  │ Gemini API   │  │ Ollama (Local)        │   │
│    └──────────────┘  └──────────────┘  └───────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 7. Technology Stack

### 7.1 Core Frameworks & Libraries

| **Category**             | **Technology**            | **Version**   | **Purpose**                                                      |
|--------------------------|---------------------------|---------------|------------------------------------------------------------------|
| Agent Orchestration      | CrewAI                    | ≥ 0.86.0      | Multi-agent pipeline design, sequential process execution        |
| Agent Tools              | CrewAI Tools              | ≥ 0.17.0      | Pre-built tool interfaces for web scraping and search            |
| LLM Abstraction          | LiteLLM                  | ≥ 1.50.0      | Unified API for multiple LLM providers (Gemini, Groq, Ollama)    |
| Backend Framework        | FastAPI                   | ≥ 0.112.0     | Asynchronous REST API with automatic OpenAPI documentation       |
| ASGI Server              | Uvicorn                   | ≥ 0.30.0      | High-performance ASGI server for FastAPI                         |
| Data Validation          | Pydantic                  | ≥ 2.8.0       | Request/response schema validation                               |
| ORM (Sync)               | SQLAlchemy                | ≥ 2.0.32      | Database ORM for session, source, and article management         |
| ORM (Async)              | aiosqlite                 | ≥ 0.20.0      | Async SQLite driver for non-blocking database operations         |
| Frontend                 | Streamlit                 | ≥ 1.38.0      | Interactive web dashboard for user interaction                   |
| Web Search               | Tavily AI API             | REST API      | Managed search and extraction with anti-bot bypass               |
| Fallback Search          | DuckDuckGo Search (ddgs)  | ≥ 6.2.0       | Free web search fallback for CLI mode                            |
| Web Scraping             | BeautifulSoup4            | ≥ 4.12.0      | HTML parsing and content extraction                              |
| HTTP Client              | Requests                  | ≥ 2.32.0      | HTTP requests to external APIs                                   |
| Configuration            | PyYAML                    | ≥ 6.0.2       | YAML-based agent and task prompt configuration                   |
| Environment Management   | python-dotenv             | ≥ 1.0.1       | .env file loading for API keys and configuration                 |

### 7.2 LLM Providers Supported

| **Provider**     | **Model**                     | **Type**       | **Cost**   |
|------------------|-------------------------------|----------------|------------|
| Google Gemini    | `gemini/gemini-3.8-flash`     | Cloud API      | Free Tier  |
| Groq             | `groq/openai/gpt-oss-20b`    | Cloud API      | Free Tier  |
| Ollama           | `ollama/llama3.1`             | Local Inference | Free (Local) |

### 7.3 Programming Language & Runtime

| **Item**             | **Detail**           |
|----------------------|----------------------|
| Language             | Python 3.10+         |
| Package Manager      | pip                  |
| Virtual Environment  | venv                 |
| Database             | SQLite 3             |
| Operating System     | Cross-platform (Windows, Linux, macOS) |

---

## 8. Module-Level Design

### 8.1 Directory Structure

```
crewai_research_crew/
├── .env                          # Environment variables (API keys, provider config)
├── .env.example                  # Template for environment configuration
├── .gitignore                    # Git ignore rules
├── requirements.txt              # Python dependencies
├── main.py                       # CLI entry point (standalone mode)
├── research.db                   # SQLite database (auto-generated)
│
├── backend/                      # FastAPI Application Tier
│   ├── main.py                   # FastAPI app, REST endpoints, background tasks
│   ├── crew.py                   # CrewAI pipeline orchestrator (HITL 2-phase)
│   ├── database.py               # Synchronous SQLAlchemy engine & models
│   ├── database_async.py         # Async SQLAlchemy engine & models (aiosqlite)
│   ├── models.py                 # Pydantic request/response schemas
│   ├── config/
│   │   ├── agents.yaml           # Agent role, goal, backstory configurations
│   │   └── tasks.yaml            # Task description & expected output configs
│   ├── agents/
│   │   └── crew_agents.py        # 5 agent definitions + LLM factory (singleton)
│   ├── tasks/
│   │   └── crew_tasks.py         # Task factory with context chaining
│   └── tools/
│       └── search_tools.py       # Tavily AI search & extraction tools
│
├── frontend/                     # Presentation Tier
│   └── app.py                    # Streamlit interactive dashboard
│
├── src/                          # CLI-Mode Pipeline (standalone)
│   ├── crew.py                   # Sequential crew orchestrator (3-agent)
│   ├── agents/
│   │   └── crew_agents.py        # Agent definitions (Researcher, Writer, Editor)
│   ├── tasks/
│   │   └── crew_tasks.py         # Task definitions with context chaining
│   └── tools/
│       └── search_tools.py       # DuckDuckGo + ScrapeWebsiteTool
│
├── config/                       # CLI-Mode Configuration
│   ├── agents.yaml               # Agent configs for standalone mode
│   └── tasks.yaml                # Task configs for standalone mode
│
└── output/                       # Generated Research Outputs
    ├── session_<id>.md           # Literature review documents
    └── crew_execution.log        # Execution trace logs
```

### 8.2 Module Descriptions

| **Module**                    | **Responsibility**                                                                  |
|-------------------------------|------------------------------------------------------------------------------------|
| `backend/main.py`            | FastAPI application with REST endpoints, session lifecycle management, and async background task orchestration |
| `backend/crew.py`            | Two-phase CrewAI pipeline: Research Phase (4 agents) and Writing Phase (1 agent) with HITL gate between phases |
| `backend/database_async.py`  | Async SQLAlchemy engine, session factory, and ORM model definitions for non-blocking DB access |
| `backend/agents/crew_agents.py` | Agent factory class with singleton LLM instantiation, supporting Gemini/Groq/Ollama providers |
| `backend/tasks/crew_tasks.py`  | Task factory with explicit context chaining between sequential tasks |
| `backend/tools/search_tools.py` | Tavily AI search and extraction tools wrapped as CrewAI `@tool` decorators |
| `frontend/app.py`            | Streamlit dashboard: topic input, session history, real-time logs, source approval UI, report download |
| `main.py`                    | CLI entry point with LiteLLM monkey-patch for Groq compatibility |
| `src/crew.py`                | Standalone sequential crew orchestrator (3-agent pipeline) for CLI mode |

---

## 9. Multi-Agent Pipeline Design

### 9.1 Full-Stack Mode — 5-Agent HITL Pipeline

The production pipeline operates in two phases with a human approval gate:

```
┌───────────────────── RESEARCH PHASE ─────────────────────┐
│                                                           │
│   ┌──────────┐    ┌──────────┐    ┌────────┐    ┌──────┐ │
│   │ PLANNER  │───▶│ SEARCHER │───▶│ READER │───▶│CRITIC│ │
│   │          │    │          │    │        │    │      │ │
│   │ Decomposes    │ Executes │    │Extracts│    │Verifies│
│   │ topic into    │ Tavily   │    │raw text│    │source│ │
│   │ sub-queries   │ searches │    │& facts │    │quality│ │
│   └──────────┘    └──────────┘    └────────┘    └──────┘ │
│                                                           │
└──────────────────────────┬────────────────────────────────┘
                           │
                    ┌──────▼──────┐
                    │  HITL GATE  │
                    │  User reviews│
                    │  & approves  │
                    │  sources     │
                    └──────┬──────┘
                           │
┌──────────────────────────▼────────────────────────────────┐
│                   WRITING PHASE                            │
│                                                            │
│   ┌──────────┐                                             │
│   │  WRITER  │                                             │
│   │          │                                             │
│   │ Synthesizes approved sources into a                    │
│   │ 1,500+ word academic literature review                 │
│   │ with citations, structure, and 2026 context            │
│   └──────────┘                                             │
│                                                            │
└────────────────────────────────────────────────────────────┘
```

### 9.2 Agent Specifications

| **Agent**   | **Role**                                     | **Tools**                       | **Input**                | **Output**                              |
|-------------|----------------------------------------------|---------------------------------|--------------------------|-----------------------------------------|
| Planner     | Senior Research Strategist & Planning Architect | None                          | Raw topic string         | Structured research plan with sub-queries |
| Searcher    | Autonomous Information Discovery Specialist  | `Tavily AI Search`              | Research plan            | Candidate URLs with snippets            |
| Reader      | Deep Document Parser & Extraction Analyst    | `Tavily AI Scraper`             | Candidate URLs           | Extraction dossier with factual claims  |
| Critic      | Rigorous Editorial Critic & Source Verifier  | None                            | Search + Reading results | Verified source dossier                 |
| Writer      | Senior Academic Fellow & Lead Technical Author | None                          | Approved sources         | 1,500+ word literature review (Markdown)|

### 9.3 CLI Mode — 3-Agent Pipeline

The standalone CLI mode uses a simplified 3-agent pipeline:

```
┌──────────────┐    ┌────────────────┐    ┌────────────────────┐
│  Senior      │───▶│  Technical     │───▶│  Editorial         │
│  Researcher  │    │  Writer        │    │  Reviewer          │
│              │    │                │    │                    │
│ DuckDuckGo + │    │ Drafts 1,000-  │    │ Verifies claims,   │
│ ScrapeWebsite│    │ 1,500 word     │    │ fixes formatting,  │
│ Tools        │    │ article        │    │ final release      │
└──────────────┘    └────────────────┘    └────────────────────┘
```

---

## 10. Database Schema

The system uses SQLite with SQLAlchemy ORM. Three tables manage the research lifecycle:

```
┌──────────────────────────┐       ┌──────────────────────────┐
│        sessions          │       │         sources          │
├──────────────────────────┤       ├──────────────────────────┤
│ id        INTEGER PK     │──┐    │ id         INTEGER PK    │
│ topic     VARCHAR        │  │    │ session_id INTEGER FK    │◀─┐
│ status    VARCHAR        │  │    │ title      VARCHAR       │  │
│ created_at DATETIME      │  └───▶│ url        VARCHAR       │  │
└──────────────────────────┘       │ snippet    TEXT          │  │
                                   │ status     VARCHAR       │  │
                                   └──────────────────────────┘  │
                                                                  │
┌──────────────────────────┐                                      │
│        articles          │                                      │
├──────────────────────────┤                                      │
│ id         INTEGER PK    │                                      │
│ session_id INTEGER FK    │──────────────────────────────────────┘
│ content    TEXT          │
│ created_at DATETIME      │
└──────────────────────────┘
```

**Session Status State Machine:**

```
pending → awaiting_approval → writing → completed
                                    └──→ failed
```

---

## 11. API Design

The FastAPI backend exposes the following RESTful endpoints:

| **Method** | **Endpoint**                          | **Description**                                           | **Request Body**         | **Response**                |
|------------|---------------------------------------|-----------------------------------------------------------|--------------------------|-----------------------------|
| `POST`     | `/sessions`                           | Create a new research session and trigger the research phase | `SessionCreate` (topic)  | `SessionStatus`             |
| `GET`      | `/sessions`                           | List all research sessions                                | —                        | `List[SessionStatus]`       |
| `GET`      | `/sessions/{session_id}`              | Get session status                                         | —                        | `SessionStatus`             |
| `GET`      | `/sessions/{session_id}/sources`      | Get discovered sources for a session                       | —                        | `List[SourceResponse]`      |
| `POST`     | `/sessions/{session_id}/approve`      | Approve/reject sources and trigger writing phase           | `SourceApprove`          | `{"message": "..."}`        |

### Pydantic Schemas

```python
class SessionCreate(BaseModel):
    topic: str

class SourceResponse(BaseModel):
    id: int
    title: str
    url: str
    snippet: str
    status: str           # pending | approved | rejected

class SourceApprove(BaseModel):
    approved_source_ids: List[int]
    rejected_source_ids: List[int]

class SessionStatus(BaseModel):
    id: int
    topic: str
    status: str           # pending | awaiting_approval | writing | completed | failed
```

---

## 12. Frontend Design

The Streamlit dashboard provides four core interaction areas:

| **Component**            | **Functionality**                                                              |
|--------------------------|-------------------------------------------------------------------------------|
| **Topic Input Panel**    | Text input for research topic with "Initiate Mission" button                  |
| **Session History Sidebar** | Lists all past research sessions with status indicators (✅ / ⏳)             |
| **Live Execution Panel** | Dual-column layout showing real-time execution logs and live document stream   |
| **Source Approval UI**   | Checkbox-based interface for reviewing and approving discovered sources        |
| **Download Button**      | One-click markdown download of the completed literature review                |

The frontend communicates with the backend exclusively via HTTP REST calls to `localhost:8000`, implementing a clean frontend–backend separation of concerns.

---

## 13. Implementation Details

### 13.1 LLM Singleton Pattern

A shared LLM instance (`_SHARED_LLM`) is used across all agents to prevent resource exhaustion from repeated instantiation:

```python
_SHARED_LLM = None

def get_configured_llm() -> LLM:
    global _SHARED_LLM
    if _SHARED_LLM is not None:
        return _SHARED_LLM
    # ... provider-specific initialization ...
    return _SHARED_LLM
```

### 13.2 LiteLLM Monkey-Patch (Groq Compatibility)

A runtime patch strips the `cache_breakpoint` field from LLM messages to fix a compatibility bug in CrewAI 1.14.x with Groq:

```python
original_completion = litellm.completion

def patched_completion(*args, **kwargs):
    if "messages" in kwargs:
        kwargs["messages"] = [
            {k: v for k, v in msg.items() if k != "cache_breakpoint"}
            for msg in kwargs["messages"]
        ]
    return original_completion(*args, **kwargs)

litellm.completion = patched_completion
```

### 13.3 Memory Isolation

All `Crew` instances are configured with `memory=False` to eliminate cross-session memory and context bleeding between independent research sessions.

### 13.4 Temporal Context Enforcement

Every agent prompt and task description in `agents.yaml` and `tasks.yaml` includes explicit 2026 temporal directives to prevent the LLM from hallucinating outdated dates — a critical measure identified during development when models repeatedly defaulted to 2022 dates.

### 13.5 Asynchronous Background Execution

Research and writing phases execute as `FastAPI.BackgroundTasks` via `asyncio.to_thread()`, ensuring the API remains responsive and non-blocking during long-running LLM inference cycles.

---

## 14. Challenges Faced & Solutions

| **#** | **Challenge**                                       | **Impact**                                                     | **Solution Implemented**                                                |
|-------|-----------------------------------------------------|----------------------------------------------------------------|-------------------------------------------------------------------------|
| 1     | **Anti-Bot Blocking (Cloudflare)**                  | Early scraping tools were systematically blocked by modern WAFs | Pivoted to **Tavily AI** managed search API, bypassing all anti-bot walls |
| 2     | **LLM Temporal Hallucination**                      | Models habitually generated 2022 dates instead of 2026         | Injected explicit temporal directives in all agent backstories and task descriptions |
| 3     | **Context Loss Across Agents**                      | Template variables (`{topic}`) were not propagated correctly   | Fixed `crew.py` to pass all variables via CrewAI `inputs` dictionary    |
| 4     | **Overly Aggressive Critic Filtering**              | Critic agent discarded all sources as "unverified"             | Refactored critic prompt to focus on data utility rather than source prestige |
| 5     | **CrewAI + Groq Compatibility Bug**                 | `cache_breakpoint` field caused Groq API errors                | Implemented LiteLLM monkey-patch to strip unsupported fields            |
| 6     | **Cross-Session Memory Bleeding**                   | Agent memory from previous sessions contaminated new sessions  | Set `memory=False` on all Crew instances                                |
| 7     | **Background Task Stability**                       | Long-running LLM calls blocked the FastAPI event loop          | Wrapped crew execution in `asyncio.to_thread()` with async DB sessions  |
| 8     | **Resource Exhaustion (Multiple LLM Instances)**    | Each agent instantiated its own LLM, consuming excess memory   | Implemented singleton pattern (`_SHARED_LLM`) for LLM instances         |

---

## 15. Testing & Validation

### 15.1 End-to-End Verification

- Full pipeline executed with diverse research topics (e.g., "Avg Indian Annual Earning", "Quantum Computing Trends 2026").
- Confirmed all 5 agents execute sequentially with correct context propagation.
- Verified HITL source approval gate correctly pauses the pipeline and resumes upon user action.

### 15.2 Integration Testing

- Tavily AI search and extraction APIs verified for reliability and anti-bot bypass.
- FastAPI endpoints tested for correct session lifecycle management (`pending → awaiting_approval → writing → completed`).
- Streamlit frontend validated for real-time log streaming, source approval workflows, and report download functionality.

### 15.3 Security Verification

- API keys loaded exclusively from `.env` via `python-dotenv`; no hardcoded credentials in source code.
- `.env` file excluded from version control via `.gitignore`.
- Telemetry opt-out configured (`OTEL_SDK_DISABLED=true`, `CREWAI_TELEMETRY_OPT_OUT=true`).

---

## 16. Results & Output

The system successfully generates comprehensive literature reviews in markdown format. A sample output (`output/session_1.md`) demonstrated the following characteristics:

- **Word Count**: 1,500+ words as specified
- **Structure**: Title, Abstract, Introduction, Historical Context, Deep Technical Analysis (partitioned by sub-topics), Comparative Evaluation, Industry Implications, Challenges & Strategic Roadmap, References
- **Citations**: Inline citations with live URLs from verified sources
- **Temporal Accuracy**: All content correctly grounded in 2026 context
- **Format**: Clean, publication-ready Markdown suitable for direct academic use

---

## 17. Future Scope

1. **Multi-User Authentication**: Implement JWT-based authentication for concurrent multi-user support.
2. **Vector Database Integration**: Add ChromaDB or Pinecone for semantic search over previously researched topics.
3. **PDF Export**: Integrate WeasyPrint or Pandoc for direct PDF/DOCX generation from markdown outputs.
4. **Agent Feedback Loop**: Implement iterative refinement cycles where the Critic can send work back to the Searcher for additional sources.
5. **Deployment**: Containerize with Docker and deploy on cloud platforms (GCP/AWS) for production availability.
6. **Citation Management**: Integrate with Zotero or Mendeley for standardized bibliographic management.
7. **Multi-Language Support**: Extend agent prompts and output formatting for non-English research synthesis.

---

## 18. Conclusion

The **Autonomous Research Assistant Crew** successfully demonstrates that a well-architected multi-agent AI system can overcome the fundamental limitations of monolithic LLMs for research-oriented tasks. By decomposing the research workflow into specialized agent roles — planning, searching, reading, critiquing, and writing — the system ensures that each stage is executed with domain-specific expertise and verifiable outputs.

The integration of the Tavily AI managed search API solved the critical infrastructure challenge of anti-bot barriers, while the human-in-the-loop approval gate provides the essential quality control layer that fully autonomous systems lack. The dual-mode architecture (CLI and full-stack web) demonstrates both rapid prototyping capability and production deployment readiness.

This project contributes to the growing body of evidence that agentic AI architectures — where multiple specialized agents collaborate through structured workflows — represent a more reliable and controllable approach to complex cognitive tasks than single-model systems. The source-verified, temporally accurate literature reviews produced by the system validate its practical utility for academic and professional research workflows.

---

## 19. References

1. CrewAI Framework Documentation — [https://docs.crewai.com](https://docs.crewai.com)
2. FastAPI Official Documentation — [https://fastapi.tiangolo.com](https://fastapi.tiangolo.com)
3. Tavily AI Search API — [https://tavily.com](https://tavily.com)
4. LiteLLM Documentation — [https://docs.litellm.ai](https://docs.litellm.ai)
5. Streamlit Documentation — [https://docs.streamlit.io](https://docs.streamlit.io)
6. SQLAlchemy Async Documentation — [https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
7. Pydantic V2 Documentation — [https://docs.pydantic.dev](https://docs.pydantic.dev)
8. Ollama Local LLM Runtime — [https://ollama.ai](https://ollama.ai)
9. Google Gemini API — [https://ai.google.dev](https://ai.google.dev)
10. Groq Cloud Inference — [https://groq.com](https://groq.com)
11. Lewis, P., et al. (2020). "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks." *NeurIPS 2020*.
12. Yao, S., et al. (2022). "ReAct: Synergizing Reasoning and Acting in Language Models." *ICLR 2023*.

---

*Lead Developer: P4hadi | B.Tech Major Project | November 2026*
