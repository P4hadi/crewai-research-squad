# Folio | Autonomous Research Assistant

Folio finds sources for a research question, lets you decide which ones to use, and drafts a report with numbered citations. Reopen past investigations from the sidebar, follow citations to the original sources, and review flagged claims before you share a report.

[Quick start](#quick-start) · [Folio workspace](#folio-workspace) · [Research modes](#research-modes) · [Integrity metrics](#integrity-metrics) · [API](#api) · [BTech report and original evaluation](BTech_Project_Report.md)

## Quick start

Run the following commands in PowerShell from the project root. Install Docker Desktop or Docker Engine with the Compose plugin. Nginx serves Folio's HTML, CSS, and vanilla JavaScript modules directly. You can run the frontend without installing Node.js or Streamlit.

### 1. Configure the backend

Create any missing files and folders. These commands preserve your existing configuration, database, and exports.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path research.db)) { New-Item research.db -ItemType File }
if (!(Test-Path output)) { New-Item output -ItemType Directory }
```

Edit `.env` and fill in the keys for your providers. Keep API keys on the backend.

| Setting | Purpose |
|---|---|
| `TAVILY_API_KEY` | [Tavily](https://app.tavily.com/) searches for sources. |
| `GROQ_API_KEY`, `PLANNER_MODEL` | [Groq](https://console.groq.com/) plans the search queries by default. |
| `GEMINI_API_KEY`, `WRITER_MODEL`, `WRITER_FALLBACK_MODELS` | The writer defaults to Gemini. Configure both providers for the default split and fallback chain. If only one provider has a key, the backend can use it for both phases. |
| `TOKEN_SAVER_MODE` | Defaults to `true`. See [Research modes](#research-modes). |
| `TARGET_SOURCES` | Defaults to 10. The curated set can be smaller when too few strong sources qualify. |
| `APIFY_API_TOKEN` | Optional. Enables deeper extraction for selected sources. |

### 2. Start Folio with Docker Compose

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Open [Folio](http://localhost:8501) once FastAPI finishes starting. The sidebar shows **Backend connected** when it can load session history. If the connection fails, check `docker compose logs --tail=50 backend frontend` and refresh the page.

| Service | Local URL | What it runs |
|---|---|---|
| `frontend` | [localhost:8501](http://localhost:8501) | Nginx serves the files in [frontend_web/](frontend_web/) on container port 80. It forwards requests under `/api/` to `http://backend:8000/`, stripping the prefix. |
| `backend` | [localhost:8000/docs](http://localhost:8000/docs) | Uvicorn runs the FastAPI app. The interactive API documentation lists the routes and request schemas. |

Compose mounts the project at `/app` in the backend. Session history lives in `research.db` and generated exports live in `output/` on the host. Nginx mounts the same output folder read-only at `/exports`. The browser uses the same origin for the interface, API calls, and downloads.

- **Upgrade from Streamlit** by running the startup commands above. Folio takes over port 8501 and reads the existing session history.
- **Rebuild only the frontend** after editing HTML, CSS, or JavaScript with `docker compose up -d --build --no-deps frontend` while the backend is running.
- **Stop both services** with `docker compose down`. The host database and saved reports persist across rebuilds.

### 3. Run an investigation

1. Choose **New Investigation**. Enter your research topic or select a suggested topic. Use **Focus or emphasis** to specify a region, time period, or perspective, then select **Start Investigation**.
2. Follow the progress indicator. Research pauses for your approval. Check each source's tier, domain, year, excerpt, and original link. Select the sources you trust or choose **Find different sources** to replace the list.
3. Edit the writer instructions if needed and choose **Approve Selected & Generate Report**. Folio tracks drafting and verification automatically.
4. Follow a numbered citation to its reference. Expand **Semantic Claim Verification** to inspect findings and evidence, then copy the report or download Markdown, BibTeX, or PDF.

## Folio workspace

- **Appearance.** On the first visit, Folio follows your system preference. Use **Light mode** or **Dark mode** in the header to switch. The browser saves your choice in `localStorage` under `theme` and applies it before the page appears. Both themes use zinc backgrounds, rose primary buttons, and violet secondary accents.
- **Session history.** Search by topic or select a saved investigation to reopen it. The sidebar collapses on desktop and opens as a drawer on small screens.
- **Report review.** The verification panel starts collapsed. Its header shows the review status and score when available. Expand individual findings to compare claims with evidence. Technical diagnostics and downloadable review metadata are available inside the panel.

## Research modes

Both modes pause for source approval before writing.

| `TOKEN_SAVER_MODE` | How the backend discovers sources |
|---|---|
| `true` (default) | A single planning call requests five queries. Python runs the searches, checks links, ranks and deduplicates sources, and searches again for gaps in coverage. |
| `false` | CrewAI runs the Planner, Searcher, Reader, and Critic sequentially. The Reader can use Tavily Extract and fall back to Apify. |

The [writing prompt](backend/config/report_writing.yaml) targets 1,200–1,500 words of prose across five cited sections and a comparison table. Python rebuilds the references from the approved sources cited in the final text.

## Integrity metrics

| Dashboard metric | How the backend calculates it |
|---|---|
| Grounding check | `PASS` requires at least one eligible approved URL and no citation number outside the range `1…N`, where `N` is the eligible URL count. |
| Citation coverage | Percentage of detected `##` or `###` body sections containing a numbered citation such as `[2]`. Check the section count as well as the percentage. |
| Verified sources | Approved HTTP URLs excluding the placeholder, shown against all approvals. |
| Body word count | Whitespace-separated items before References, with URLs removed. Heading and table text can contribute. |

A report can pass the numbering check with uncited sections. To check factual accuracy, compare the claims and table values with the linked evidence.

The [original project evaluation](BTech_Project_Report.md) records the results from the evaluated build. The metrics above describe the report you have open in Folio.

## Reports and storage

- **Markdown** and **Copy Report** use the saved report text. Folio can also load the numbered Markdown file for an older session with no report text in SQLite.
- **BibTeX** downloads the saved bibliography. Nginx serves numbered files at `/exports/session_<id>.bib` and `/exports/session_<id>.md`. Keep the original `output/` directory when moving the project so past downloads remain available.
- **PDF** is rendered on demand from the stored report using fpdf2. It supports wrapped tables and clickable numbered references.

## API

The table lists FastAPI routes on port 8000. When calling through Folio on port 8501, prefix each route with `/api`. For example, `GET /api/sessions` forwards to `GET /sessions`.

| Method | Route | Purpose |
|---|---|---|
| POST | `/sessions` | Submit a `topic` and optional `special_instructions` to schedule research. |
| GET | `/sessions` | List sessions for the history sidebar. |
| GET | `/sessions/{id}` | Read status, timestamps, final report, integrity metrics, and claim verification. |
| GET | `/sessions/{id}/sources` | List source IDs, titles, URLs, excerpts, tiers, years, and link status. |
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
| [frontend_web/](frontend_web/) | Folio HTML, CSS, JavaScript modules, and logo |
| [frontend_web/nginx.conf](frontend_web/nginx.conf), [Dockerfile](frontend_web/Dockerfile) | Static files, API proxy, and read-only access to numbered exports |
| [docker-compose.yml](docker-compose.yml) | Frontend and backend services, ports, and storage mounts |
| [frontend/app.py](frontend/app.py) | Original Streamlit interface retained for reference |

---

## 📜 License

Developed as a B.Tech Major Project in Artificial Intelligence & Machine Learning (2026).
**Developer:** P4hadi
