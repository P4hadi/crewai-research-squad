# BTech Project Report — Autonomous Research Assistant Crew

**Developer:** P4hadi  
**Year:** 2026  
**Domain:** Artificial Intelligence & Machine Learning  
**Implementation reviewed:** `d8f6691`<br>
**Original evaluation:** v1.0, Sessions 3–5 (Section 6)

## 1. Executive Summary

The Autonomous Research Assistant Crew helps a student turn a research question into a literature review. A reviewer chooses the evidence before the system drafts the report. This gives the reviewer a chance to reject irrelevant links, request different sources, and narrow the scope of the analysis.

The default workflow uses one language-model call to plan searches. Python retrieves and ranks the results. An alternative workflow delegates discovery to four CrewAI agents. Both routes pause for human approval before a CrewAI writer synthesizes the selected evidence. The backend builds the bibliography, stores the report in SQLite, and calculates citation and length metrics. The dashboard supports Markdown, BibTeX, and PDF export.

Section 6 preserves the original v1.0 evaluation. The architecture and writing requirements below describe the current implementation. The historical scores apply to the three audited sessions.

## 2. Problem Statement

A literature review requires relevant sources, an explanation of how they compare, and enough evidence for a reader to check the claims. Language models can produce plausible links or figures that lack support. Search results can also repeat a publisher, omit important context, or provide only a short excerpt.

The project addresses three questions.

1. How can the system discover relevant sources while limiting model calls during search?
2. How can a reviewer control which material reaches the writer and trace a citation back to a selected URL?
3. Which checks can Python perform on a completed report, and which judgments still require reading the evidence?

## 3. Technology Stack

| Component | Implementation | Responsibility |
|---|---|---|
| User interface | Streamlit, Requests | Topic entry, history, elapsed time, source approval, metrics, and downloads |
| Web service | FastAPI, Uvicorn, Pydantic | Request validation, session endpoints, and background research and writing tasks |
| Orchestration | CrewAI, LiteLLM, PyYAML | Agent roles, task context, provider configuration, and writing instructions |
| Language models | Groq, Gemini, or Ollama | A configured provider supplies the planner and writer. The Groq branch uses a 4,096-token output budget for the shared model and three retries. |
| Retrieval | Tavily Search, Tavily Extract, optional Apify | Search results and excerpts, with a separate extraction tool for the Reader |
| Storage | SQLite, async SQLAlchemy, aiosqlite | Persistent sessions, source decisions, and article content |
| Export | Python, fpdf2 | Numbered references, Markdown, BibTeX, and PDF |
| Deployment | Docker Compose or local Python | FastAPI on port 8000 and Streamlit on port 8501 |

## 4. System Architecture and Workflow

### 4.1 Session lifecycle

The dashboard sends a topic to `POST /sessions`. FastAPI creates a `pending` session and schedules discovery in the background. Streamlit polls the session endpoint while the work runs. Successful discovery moves the session to `awaiting_approval`. A research exception leads to `failed`.

The reviewer can request a new search or approve a selection. Reloading adds the previous URLs and domains to the exclusion sets, removes the session's old source and article records, and starts discovery again with status `researching`. Approval records each decision, saves the special instructions, and moves the session to `writing`. The writer runs in the background. The dashboard retrieves the saved report when the session reaches `completed`.

### 4.2 Source discovery

**Default mode (`TOKEN_SAVER_MODE=true`).** The planner has a 600-token output budget and requests three queries as a JSON array. The parser can recover quoted strings or lines, removes duplicates, and uses the topic if no usable query remains. FastAPI delegates blocking planner and search work to worker threads.

Tavily receives an advanced search request for up to ten results per query. The search tool applies blocked domains and reload exclusions. Python removes duplicate URLs and ranks candidates using domain preferences, query overlap, and factual markers such as numbers, percentages, and currency symbols. For example, a government domain earns a ranking boost. The reviewer still needs to check whether the page addresses the topic.

The ranking stage selects up to six candidates. The parser checks external URLs against the Tavily registry and filters repeated domains. When fewer than three sources survive, it can supplement the list from the registry, up to five entries. An aggregate placeholder can appear if no usable source remains. The writer excludes that placeholder from the bibliography.

**Full agent mode (`TOKEN_SAVER_MODE=false`).** A sequential CrewAI process links the Planner's search strategy, the Searcher's Tavily results, the Reader's extracted content, and the Critic's assessment. The Reader tries Tavily Extract first. Thin or failed extractions can trigger Apify's `website-content-crawler` when credentials are available. This route uses the same source review and writing stages as the default route.

### 4.3 Human review and writing

The dashboard displays source titles and URLs with checkboxes selected by default. It derives badges from domain patterns. The reviewer can remove sources and enter special instructions, such as a regional focus or a preference for a particular comparison.

The backend numbers eligible approved sources and sends their titles, URLs, and excerpts to the Writer. The sentence extraction helper defaults to 750 characters. The writing task receives at most **600 characters per source**. The planner and writer have separate generation budgets, and the CrewAI research and writing crews each set `max_rpm=2`.

The active [report prompt](backend/config/report_writing.yaml) sets a **1,050-word minimum** and a **1,200–1,500-word target**. It asks the writer to use every approved source, cite claims with bracketed numbers, and omit comparison rows that lack evidence. These instructions guide generation. The backend records the resulting length and coverage without enforcing the word target as a completion condition.

| Requested body section | Word target | Evidence and structure |
|---|---:|---|
| Abstract | 120–160 | One or two inline citations |
| Key Technical Trends & Empirical Findings | 320–400 | Three paragraphs with cited findings |
| Deep Architecture Analysis & Comparative Overview | 300–380 | Two or three paragraphs and a comparison table supported by excerpts |
| Implementation Challenges & Practical Solutions | 220–300 | Three paragraphs, each with at least one citation |
| Strategic Conclusion & Future Outlook | 160–220 | Two paragraphs with citations |

### 4.4 Final report and exports

Python strips a generated References block and appends numbered Markdown links using the approved source list. The backend stores the final Markdown in `sessions.final_report` and synchronizes the corresponding `articles` record. It also attempts to write `output/session_<id>.md` and `output/session_<id>.bib`. The BibTeX generator uses fixed year and access-date fields, so those entries need bibliographic review.

Streamlit renders the report from the API and removes the leading title from the display to avoid repeating the investigation heading. Markdown downloads use the stored text. BibTeX downloads depend on the shared file. The PDF endpoint renders the saved report on demand, wraps table cells, links numbered references, and converts symbols such as ≤, ≥, and ± to text equivalents.

## 5. Implementation and Verification

### 5.1 Component responsibilities

| Module | Role |
|---|---|
| [backend/main.py](backend/main.py) | FastAPI routes, discovery modes, approval, writing, reference assembly, and integrity calculations |
| [backend/tools/search_tools.py](backend/tools/search_tools.py) | Tavily and Apify requests, blocked domains, search registries, and sentence extraction |
| [backend/crew.py](backend/crew.py) | Sequential research tasks and the separate post-approval writing task |
| [backend/agents/crew_agents.py](backend/agents/crew_agents.py) and [backend/tasks/crew_tasks.py](backend/tasks/crew_tasks.py) | Model settings, tool access, task dependencies, and prompts loaded from `backend/config/` |
| [backend/database_async.py](backend/database_async.py) and [backend/models.py](backend/models.py) | Database tables and API schemas |
| [backend/pdf_exporter.py](backend/pdf_exporter.py) and [frontend/app.py](frontend/app.py) | PDF layout and the interactive review dashboard |

### 5.2 Interpreting integrity metrics

The session detail endpoint computes `integrity_metrics` from the saved report and approved source rows. The calculation uses Python and requires no additional model call.

| Metric | Calculation | Interpretation |
|---|---|---|
| Body Word Count | Remove URLs and split the text before References on whitespace. | Headings, table cells, and citation markers may contribute to the count. |
| Citation Coverage | Divide the number of detected level-two or level-three body sections containing a numbered citation by the total detected sections. | A 4/4 result gives 100% even if a required fifth section is missing. |
| Verified Sources | Count approved URLs beginning with `http` after excluding the placeholder. | This measures eligible URL rows. Source quality requires separate review. |
| Grounding Check | Require at least one eligible URL and zero distinct citation numbers outside the allowed range. | The API returns `PASS` or `WARNING`. The dashboard displays the warning as `CHECK`. |

For example, if a report has three eligible sources, a citation to `[4]` triggers a warning. A citation to `[2]` passes the range test even if the second source discusses a different subject. A reviewer must compare each claim with its source to establish factual support.

### 5.3 Reproducing a review

Follow the [installation and startup instructions](README.md#quick-start). Record the topic, model, research mode, approved URLs, and special instructions for each run. Compare the five requested headings with the dashboard's section count. Inspect the comparison table against the source material and test the numbered links in the exported PDF. Record new runs separately so the original evaluation remains comparable.

## 6. Results & Ablation Evaluation

**Original v1.0 evaluation.** The results and fix descriptions below retain the wording, snippet limits, and scores of the original study. Sections 4 and 5 describe the subsequent implementation.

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

### 6.1 Data handling and limitations

The project excludes `.env` from Git and the Docker build context. Compose mounts the project directory into both services at runtime. FastAPI serves the report from SQLite, while the frontend reads BibTeX files from shared storage.

The search registries and reload exclusions live in backend process memory. Concurrent investigations can share this state, and a restart clears it. The writer looks up excerpts in the registry, so an approval after a restart can supply less evidence than the original search collected. A short excerpt can also omit qualifications from the full article.

### 6.2 Future Scope

- Store retrieved excerpts and exclusions per session so that approvals survive backend restarts with the same evidence.
- Compare each claim with the cited passage and flag unsupported numbers for human review.
- Add direct PDF and arXiv ingestion for studies whose methods and tables require full-text access.
- Evaluate both discovery modes on the same topics, recording retrieval quality, model usage, latency, and citation coverage.

## 7. Conclusion

The original evaluation recorded a rise from approximately 4/10 in Session 3 to 7.5/10 in Session 4 and 8.5/10 in Session 5. Session 5 cited all five body sections and contained 914 body words. That result predates the current 1,050-word prompt minimum.

The current system gives reviewers a choice of discovery workflows, a source approval step, and three export formats. Its automated checks identify out-of-range citations and gaps in section coverage. Evaluating the accuracy of individual claims still requires reading the cited evidence.

*Report generated for B.Tech Major Project evaluation — 2026.*
