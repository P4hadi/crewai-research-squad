# Autonomous Research Assistant Crew 🚀

Enter a topic, review the sources, and generate a literature review with numbered citations. The Streamlit dashboard keeps a history of investigations and offers Markdown, BibTeX, and PDF downloads.

[Quick start](#quick-start) · [Research modes](#research-modes) · [Integrity metrics](#integrity-metrics) · [API](#api) · [BTech report and original evaluation](BTech_Project_Report.md)

## Quick start

Run these commands in PowerShell from the project root. You need a [Tavily API key](https://app.tavily.com/) and a configured language model. This example uses [Groq](https://console.groq.com/).

### 1. Configure the backend

Copy the template for a new installation. If you already have a `.env` file, edit it in place.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set these entries in `.env` for the Groq example. The supplied template selects Ollama and lists a different Groq model.

```dotenv
LLM_PROVIDER=groq
GROQ_MODEL=groq/openai/gpt-oss-20b
GROQ_API_KEY=your_groq_key
TAVILY_API_KEY=your_tavily_key
TOKEN_SAVER_MODE=true
```

| Setting | Purpose |
|---|---|
| `LLM_PROVIDER` | Select `groq`, `gemini`, or `ollama`. The model factory defaults to Gemini if the variable is absent. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Configure Gemini when selected. |
| `OLLAMA_MODEL`, `OLLAMA_BASE_URL` | Point the backend at a running Ollama server. In Docker, use an address reachable from the backend container. |
| `APIFY_API_TOKEN` | Optional fallback for the Reader when Tavily Extract fails or returns too little content. |
| `ASYNC_DATABASE_URL` | Defaults to `sqlite+aiosqlite:///./research.db`. The database module reads this at import time. Set overrides in the backend process environment before startup. |
| `BACKEND_URL` | Streamlit defaults to `http://localhost:8000`. Compose sets `http://backend:8000` for the frontend service. |

### 2. Start the application

**Docker Compose** requires Docker Desktop or Docker Engine with Compose. On a fresh checkout, create the host database file before mounting it.

```powershell
if (!(Test-Path research.db)) { New-Item research.db -ItemType File }
docker compose up --build -d
docker compose logs --tail=20 backend
```

Compose mounts the project at `/app` and persists `research.db` and `output/` on the host. The backend loads the mounted `.env` at startup. Restart the backend after changing `TOKEN_SAVER_MODE`. Run `docker compose down` to stop both services.

**Local Python** requires Python 3.10 or newer. Start FastAPI in one terminal.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Start Streamlit in a second terminal from the same directory.

```powershell
.\venv\Scripts\python.exe -m streamlit run frontend/app.py
```

Open the [dashboard](http://localhost:8501) or the [interactive FastAPI documentation](http://localhost:8000/docs).

### 3. Run an investigation

1. Select **New Investigation**, enter a topic, and click **Initiate Mission**.
2. At `awaiting_approval`, review the source titles and open the links to inspect the evidence. Uncheck irrelevant sources or use **Reload / Search Different Sources** to exclude the current URLs and domains and search again.
3. Add any **Special Instructions** for the writer, then choose **Finalize & Synthesize**.
4. Open the completed report from the sidebar, review its citations, and choose **MD**, **Bib**, or **PDF**.

## Research modes

Both modes pause for source approval and use the same CrewAI writer afterward.

| `TOKEN_SAVER_MODE` | How the backend discovers sources |
|---|---|
| `true` (default) | One planner call requests three queries with a 600-token budget. Python runs Tavily searches, removes duplicate URLs, ranks candidates, and selects up to six before parsing. |
| `false` | CrewAI runs the Planner, Searcher, Reader, and Critic sequentially. The Reader can use Tavily Extract and fall back to Apify. The Writer is the fifth agent, invoked after approval. |

The default ranking rewards selected academic, government, and publisher domains, query overlap, and numerical evidence. The parser checks URLs against Tavily's search registry, filters excluded URLs and repeated domains, and can supplement a short list. If no usable URL survives, an aggregate placeholder may appear. Reload to look for citable sources.

The writer receives numbered titles, URLs, and **up to 600 characters of excerpt per source**. The extraction helper defaults to 750 characters, but the writer input has its own limit. The [writing prompt](backend/config/report_writing.yaml) requests at least 1,050 words, targets 1,200–1,500, and asks for five cited sections and a comparison table. Python rebuilds the references from approved sources.

## Integrity metrics

| Dashboard metric | How the backend calculates it |
|---|---|
| Grounding check | `PASS` requires at least one eligible approved URL and no citation number outside the range `1…N`, where `N` is the eligible URL count. |
| Citation coverage | Percentage of detected `##` or `###` body sections containing a numbered citation such as `[2]`. Check the section count as well as the percentage. |
| Verified sources | Approved HTTP URLs excluding the placeholder, shown against all approvals. |
| Body word count | Whitespace-separated items before References, with URLs removed. Heading and table text can contribute. |

A report can pass the numbering check with uncited sections. To check factual accuracy, compare the claims and table values with the linked evidence.

## Reports and storage

- **Markdown** comes from `sessions.final_report` in SQLite. The backend also attempts to save `output/session_<id>.md`.
- **BibTeX** comes from `output/session_<id>.bib`. The dashboard disables the download when the file is unavailable. Review the fixed year and access date in generated entries before submission.
- **PDF** is rendered on demand from the stored report using fpdf2. It supports wrapped tables, clickable numbered references, and text substitutions for common math symbols.

## API

| Method | Route | Purpose |
|---|---|---|
| POST | `/sessions` | Submit a `topic` and schedule research. |
| GET | `/sessions` | List sessions for the history sidebar. |
| GET | `/sessions/{id}` | Read status, timestamps, final report, and integrity metrics. |
| GET | `/sessions/{id}/sources` | List source IDs, titles, URLs, snippets, and review status. |
| POST | `/sessions/{id}/reload` | Replace the current sources and restart discovery with exclusions. |
| POST | `/sessions/{id}/approve` | Submit `approved_source_ids`, `rejected_source_ids`, and optional `special_instructions` to start writing. |
| GET | `/sessions/{id}/export/pdf` | Download the PDF. Returns 404 for an unknown session or missing report. |

## Project structure

| Files | Responsibility |
|---|---|
| [backend/main.py](backend/main.py), [backend/models.py](backend/models.py) | Session routes, background tasks, ranking, approval, references, and metrics |
| [backend/crew.py](backend/crew.py), [agents](backend/agents/crew_agents.py), [tasks](backend/tasks/crew_tasks.py) | CrewAI orchestration, model selection, and task context |
| [backend/config/](backend/config/) | Active agent, research, and report prompts |
| [backend/tools/search_tools.py](backend/tools/search_tools.py) | Tavily, Apify, sentence extraction, and source registries |
| [backend/database_async.py](backend/database_async.py), [backend/pdf_exporter.py](backend/pdf_exporter.py) | SQLite persistence and PDF rendering |
| [frontend/app.py](frontend/app.py) | Streamlit history, source review, metrics, and downloads |

---

## 📜 License

Developed as a B.Tech Major Project in Artificial Intelligence & Machine Learning (2026).
**Developer:** P4hadi
