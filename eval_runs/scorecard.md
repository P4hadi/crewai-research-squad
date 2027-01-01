# Live pipeline evaluation

All rows use an independent audit of the final Markdown, the actual evidence supplied to the writer and primary publications. Provider scores do not enter the rubric. A missing deliverable earns no points. A deployment failure is recorded separately from provider quotas.

| Run | Commit | Accuracy /4 | Sources /2 | Synthesis /2 | Citations /1 | Writing /1 | Total /10 | Three main issues |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | 4926d61 | 0 | 0 | 0 | 0 | 0 | 0 (failed) | No final report, metric cell rejected on both logged retries, failed task suppressed the final error |
| 2 | ec9f571 | 0 | 0 | 0 | 0 | 0 | 0 (failed) | Primary Writer returned 503 before and after its five-second retry. The fallback draft exceeded the word limit. Its comparison table also failed validation. |
| 3 | 8e7e8ec | 1.9 | 1.0 | 1.2 | 0.7 | 0.7 | 5.5 | L9 loses the billion multiplier. L4/11/19 corrupt the outlay. L20/33 turn forecasts into production. |
| 4 | f1b631a | 2.6 | 1.0 | 1.4 | 0.8 | 0.8 | 6.6 | L19 forecast recorded as output. L32 expands chips to SSDs. L49/51 generic PDF and social post. |
| 5 | 3ba8631 | 2.4 | 0.9 | 0.9 | 0.7 | 0.8 | 5.7 | L6 confuses listings with deployment. L28 misattributes a secondary report. L25 omits model-level analysis. |
| Healthcare holdout | 3ba8631 | 3.2 | 1.2 | 1.5 | 0.8 | 0.8 | 7.5 | L16-17 mismatched endpoints. L20 broadens the forecast. L43/45 fragment and affiliation used as titles. |

## How to interpret the runs

The first two runs failed to deliver a manuscript. The zeros measure delivery. The first saved draft was iteration 3. No missing report was reconstructed. The run-2 guardrail transcript (line 163) reports 1,639 prose words and an invalid measurement. Rows 179-184 include compact counts, but the old error did not identify the triggering cell.

Runs 2-4 reused the first ten approved excerpts. Runs 5 and the holdout each retrieved ten new sources. After the primary Writer returned two 503s in run 2, runs 3-5 and the holdout used the configured Gemini Flash Lite fallback directly. Differences reflect model and evidence variation as well as code edits. Claim review returned BadRequestError on 3 and 4, then passed on 5 and the holdout. All grading below is independent. Line numbers count blank lines in the saved Markdown.

## Line audit

### [Iteration 3](iter_3.md) (1,396 prose words, 9/9 references cited)

- L4 attributes Cabinet action to the plant opening without evidence of causality. L4, 11 and 19 print 1.27,500 instead of the [approved 1,27,500 crore](https://www.pib.gov.in/Pressreleaseshare.aspx?PRID=2284784&lang=2&reg=48). L33 uses a different grouping.
- L9 drops the scale suffix from the parameter count. It also links two February snapshots of different milestones as sequential releases. L20 and 33 assert realized output despite [Micron's forecast](https://investors.micron.com/news/press-release/2026/Micron-Celebrates-Opening-of-Indias-First-Semiconductor-Assembly-and-Test-Facility-02-28-2026/default.aspx). L33 invents a deliberate delay strategy.
- L22 adds a training share absent from the cited excerpts. L24 infers a training trade-off from benchmark differences. L43-44 repeat one government announcement through a second publisher. L46 is a social post. L51 gives no descriptive document title.

### [Iteration 4](iter_4.md) (1,470 prose words, 10/10 references cited)

- L6 and 18 restore the correct outlay. L19 still treats a projection as actual production, contradicting the qualification in L23. L32 extends the chip count to solid-state drives. The cited company statement quantifies chips only.
- L10 treats the summit as a subsequent milestone without dating both February events. L30 asserts that the subsidy absorbed market volatility without a supporting evaluation. L37 generalizes a specific pilot release schedule.
- L42-43 repeat a release and its retelling. L49 and 51 rely on a generic summary and a social post. L8 and 30 repeat the scaling figures without resolving the [official June snapshot](https://www.pib.gov.in/FactsheetDetails.aspx?ModuleId=16&NoteId=150860&id=150860&lang=1&reg=1) of over 45,000 shared GPUs. Listed, available and deployed units require separate definitions.

### [Iteration 5](iter_5.md) (1,260 prose words, 9/9 references cited)

- L6 equates vendor listings with actual deployments, despite L8 noting mixed accelerator types. L16 changes the lower bound from 34,000 to 38,000 without explaining snapshot dates. L21 combines price ranges into one discount without a consistent baseline.
- L25 mentions model development as one pillar but supplies no indigenous model comparison. L28 attributes the lack of confirmation to a parliamentary disclosure while the supplied excerpt attributes it to a news outlet. L30 infers a cause for spending delays and a change in approval thresholds from counts alone.
- L32 cites a release index for implementation detail. L42 contains a navigation header and L46 ends mid-title. L35-37 repeat capacity ambitions without resolving the coverage gap.

### [AI Healthcare in India](holdout.md) (1,351 prose words, 9/9 references cited)

- L16-17 compare any diabetic retinopathy with referable disease. The [study](https://pubmed.ncbi.nlm.nih.gov/41857844/) reports 95.8% sensitivity and 93.1% specificity for the human-led referable endpoint, versus 93.3% and 85.1% for offline AI. L22 correctly highlights ungradable images but misses this matched comparison.
- L6 assumes localized data and cross-validation beyond the excerpt. L19 implies field evaluation where the paper summary describes potential use. L20 expands a healthcare AI forecast to the health technology sector. L24 interprets the forecast as realized capital inflow. L8's [public health figures](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2227410&lang=1&reg=1) have stronger support.
- L43 truncates a sentence, L45 uses an affiliation as a paper title, and L49 cites a compilation of company and US statistics. Repeated spelled-out numbers in L10 and L24 reduce readability.

## Decision

Keep the branch separate. The best main-topic score was 6.6/10. After the holdout, the regression was reverted in ccb8726, restoring the iteration 4 code. A final prompt change in edc79cc restricts comparison tables to observed results with matching endpoints. It passed import, compilation and 60 tests. It has no live score. The branch therefore retains the iteration 4 verifier availability risk. No experimental code was merged into main.
