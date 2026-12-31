# Project scope – Credit Risk Analyzer (version 1)

- **Status:** Frozen (new ideas go to the [version 2 list](#11-version-2-list))
- **Owner:** project author
- **Reviewer:** internship supervisor

## 1. Objective

Credit risk analysts spend up to a full morning per credit file opening PDFs, retyping figures and checking them by hand. Manual entry causes errors (wrong line, misplaced comma, value taken from the wrong year) and does not scale.

Version 1 automates the reading, extraction, checking and analysis of Tunisian company financial statements, using an LLM that **runs locally**, while the analyst keeps control of every figure used and every decision.

## 2. Users

| User | What they do with the tool |
|---|---|
| Credit risk analyst | Uploads statements, accepts or chooses the line of each figure, reads ratios, asks the agent questions, exports the report |
| Credit committee (indirect) | Reads the generated analysis report |

## 3. In scope

### Product

| Feature | Description |
|---|---|
| Document upload | Digital **and scanned** PDFs |
| Statement detection | Find the 4 statements: balance sheet assets, balance sheet equity and liabilities, income statement, cash flow statement. Notes are stored as text. |
| Figure extraction | Map each line to a standard field, with its period (N, N-1) and its column type (real / adjustment / pro forma) |
| Automatic checks | Totals add up; assets = equity + liabilities; each extracted number appears in the source document; unit detected |
| Analyst review | Ratio by ratio, for each figure it needs, the analyst sees the proposed line coloured in its table next to the PDF page, and accepts it or clicks the right cell instead. When the automatic reading is wrong, the analyst corrects the table itself, cell by cell; the text read from the PDF is kept beside the correction. The report uses accepted figures only and marks the corrected ones. |
| Ratios | Liquidity, debt, profitability and coverage ratios, calculated by code from the figures, on real (non pro forma) figures; each ratio shows whether its figures are accepted |
| AI agent | Answers analyst questions by combining the accepted figures and the notes, citing pages |
| Analysis report | PDF from the accepted figures: key figures, ratios and their change, factual alerts, points from the notes, a short summary written by the local LLM (numbers put in by code) that the analyst can edit. Only for documents in scope. **No loan recommendation.** |
| Company page | Documents analyzed for a company and the trend of its main ratios over the years |

### MLOps / LLMOps requirements

These describe **what** the system must guarantee. The tools that provide them are chosen in the architecture document.

| Capability | Description |
|---|---|
| Test set ("golden set") | Hand-checked values for about 10 documents, digital and scanned |
| Evaluation | Scores extraction against the test set (field accuracy, digital vs scanned) |
| Experiment tracking | Records each experiment (model, prompt, OCR settings, score) so they can be compared |
| LLM tracing | Records each LLM call and its answer, to understand errors |
| Local model serving | The LLM runs on the bank's own machines |
| Persistent storage | Companies, figures, the analyst's choices and searchable notes are saved |
| One-command deployment | The whole application starts with a single command |
| Continuous integration | Tests and checks run automatically on every change |
| Continuous delivery | Every version merged into the main branch is packaged automatically, ready to run |
| Data versioning | The test set and sample documents are versioned, so results can be reproduced |
| Monitoring | A page showing, per document and over time: processing time, analyst correction rate, failed checks, LLM errors and response times |

### Accepted documents

Defined in [decision 001](decisions/001-version-1-scope.md): annual statements, individual (not consolidated), companies outside the financial sector. Pro forma statements are accepted and labeled. Other documents trigger a warning.

## 4. Out of scope

- Automatic download from the CMF website
- Any loan recommendation or decision (approve / reject)
- Banks, insurers and investment funds (different accounting formats)
- Comparison dashboard across companies or sectors
- Data drift detection (needs months of real production documents)
- User accounts and permissions

## 5. Deliverables

1. Public GitHub repository with clean history
2. Application that starts with one command
3. Evaluation report with accuracy figures (`docs/evaluation.md`)
4. Architecture document and decision records (`docs/`)
5. README with demo video or GIF

## 6. Success criteria

| Criterion | Target |
|---|---|
| Fields extracted correctly, digital PDFs | ≥ 95 % |
| Fields extracted correctly, scanned PDFs | ≥ 85 % |
| Errors caught by automatic checks or shown to the analyst before the figures are accepted | 100 % of failed checks shown |
| Time to process one file (upload → ratios from accepted figures), excluding analyst reading time | < 10 minutes |
| Agent answers citing a source page | Every answer based on the documents |

## 7. Constraints

- **Confidentiality:** the LLM runs locally; no document is sent to an external service.
- **Language:** documents are in French.
- **Hardware:** development laptop with a 6 GB GPU and 32 GB RAM, so models of about 7B parameters.

## 8. Assumptions

- Statements follow the Tunisian accounting system format.
- Public statements on the CMF website are representative of what the bank receives.
- Simulated scans (digital PDFs turned into degraded images) are close enough to real scans for testing. They are labeled as simulated.

## 9. Risks

| Risk | Impact | Plan B |
|---|---|---|
| OCR accuracy on poor scans is low | More values flagged for review | Analyst review catches them; report scan accuracy honestly |
| The 7B local model is too slow or inaccurate | Slow processing, more corrections | Use rules for known line labels and the LLM only for unknown ones; try another small model |
| Too few scanned company documents | Weak evaluation on scans | Create simulated scans from digital PDFs |
| Schedule slips | Unfinished features | Build in priority order: the agent, report and company page come last |



## 10. Stakeholders

| Who | Role |
|---|---|
| Project author | Builds the project and makes product decisions |
| Internship supervisor | Reviews the result |
| Credit analysts (future users) | Validate that the tool fits their work |

## 11. Version 2 list

- Automatic download from the CMF website
- Banks, insurers and funds (new statement types through configuration)
- Comparison dashboard across companies and sectors
- Consolidated statements (group view)
- Data drift detection
- Preliminary credit opinion, once validated with the bank's analysts
