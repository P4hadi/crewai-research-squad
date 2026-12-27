# Live pipeline evaluation

All rows use an independent audit of the final Markdown, the actual evidence supplied to the writer and primary publications. Provider scores do not enter the rubric. A missing deliverable earns no points. A deployment failure is recorded separately from provider quotas.

| Run | Commit | Accuracy /4 | Sources /2 | Synthesis /2 | Citations /1 | Writing /1 | Total /10 | Three main issues |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | 4926d61 | 0 | 0 | 0 | 0 | 0 | 0 (failed) | No final report, metric cell rejected on both logged retries, failed task suppressed the final error |
| 2 | ec9f571 | 0 | 0 | 0 | 0 | 0 | 0 (failed) | Primary Writer returned 503 before and after its five-second retry. The fallback draft exceeded the word limit. Its comparison table also failed validation. |
| 3 | — | — | — | — | — | — | — | Paused under the persistent-provider-error rule. |
| 4 | — | — | — | — | — | — | — | Not run. |
| 5 | — | — | — | — | — | — | — | Not run. Healthcare holdout pending. |

## Audit evidence

Both iterations ended without final Markdown. The zeros record failed delivery. Neither draft received a publication-quality grade. The second iteration reused the ten approved sources from the first retrieval.

The isolated iteration 2 guardrail transcript, line 163, records 1,639 prose words and the repeated measured-outcome error. Lines 177–184 show the final attempted comparison table. Line 182 gives “106B MoE and 120B open-source parameters”, a compact quantity format that merits a validator regression test. The guardrail message does not identify which row triggered rejection.

The temporary database records failed status and no final report. No report Markdown or holdout scores were generated. Leave the experimental change unmerged until a live report and a holdout both pass the requested audit.
