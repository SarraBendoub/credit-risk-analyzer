# Architecture

This document describes **how** the system is built. What it must do is in the [scope](scope.md); why each major choice was made is in the [decision records](decisions/).

**Contents**

1. [Overview](#1-overview): the components and their roles
2. [Non-functional requirements](#2-non-functional-requirements): the constraints that explain the design
3. [Main scenario](#3-main-scenario-from-upload-to-review): what happens when an analyst uploads a document
4. [Document pipeline](#4-document-pipeline): the processing steps
5. [Background processing](#5-background-processing): jobs and document statuses
6. [Data model](#6-data-model): what is stored
7. [API](#7-api): how the interface talks to the system
8. [AI agent](#8-ai-agent): questions on figures and notes
9. [Quality](#9-quality-evaluation-and-monitoring): evaluation and monitoring
10. [Delivery](#10-delivery): Docker, CI/CD, data versioning
11. [Failure handling](#11-failure-handling)
12. [Scaling](#12-scaling-not-built-by-design)
13. [Key decisions](#13-key-decisions)

## 1. Overview

```mermaid
flowchart LR
    analyst([Credit analyst])

    subgraph app [Application - Docker Compose]
        ui[Web interface<br/>Streamlit]
        api[API<br/>FastAPI]
        worker[Pipeline worker]
        db[(PostgreSQL<br/>+ pgvector)]
        files[(File storage<br/>PDFs, reports)]
        mlflow[MLflow<br/>experiments + traces]
    end

    llm[Local LLM<br/>Ollama]

    analyst --> ui
    ui --> api
    api --> db
    api --> files
    worker --> db
    worker --> files
    worker --> llm
    api --> llm
    worker -. traces .-> mlflow
    api -. traces .-> mlflow
```

| Component | Role | Tool |
|---|---|---|
| Web interface | Upload and review screen, figures and ratios, agent chat, company page, monitoring page | Streamlit |
| API | Single entry point: receives uploads, serves data, runs the agent, generates reports | FastAPI |
| Pipeline worker | Processes documents in the background (reading, OCR and extraction take minutes) | Python process |
| Database | Companies, documents, extracted values, corrections, ratios, notes for search, jobs, metrics | PostgreSQL + pgvector |
| File storage | Original PDFs and generated reports. The database stores only their path. | Folder mounted as a Docker volume |
| Local LLM | Maps unknown labels to fields, answers agent questions, writes the report summary; also embeddings | Ollama |
| Experiment tracking | Evaluation runs and LLM call traces | MLflow |

The review screen follows the analyst's work in six tabs under a band that names the company, its period, its main figures and how many figures are accepted. The choice of the document (digital and scanned ones listed apart), the upload and the deletion are in one menu of that band; the processing is followed step by step while it runs, and the address of the screen names the document, so it stays open after a refresh.

- **Document** shows the whole PDF in a viewer bundled with the interface (no outside request, so the document stays on the machine), next to what the pipeline found about it (company, period end, unit, kind, warnings, with "not found" where a detail is missing), the required figures that were not found, and what each page holds. A switch, for whoever checks the pipeline, shows every page as Docling read it: its text and its raw tables, with a frame around every cell, one colour per column.
- **Verify** shows each statement page next to its table as extracted, with every row and column in the order of the document. Pointing at a row (mouse or Tab key) highlights its amounts on the PDF page. Every amount is written the same way for every document (`(150 229)` becomes `-150 229`). A row printed without a label, such as the net amount below "Moins : amortissements", shows the name of its figure in italics, because that name is not in the PDF. An amount no ratio or check needs has a dotted underline and gives its reason when pointed at. The analyst can correct the table cell by cell (corrected cells are underlined in green), and accept every figure of the page at once.
- **Ratios** is where the analyst works, ratio by ratio (step 8). A ratio is shown with its value for two periods and its formula written with the printed lines it uses, cut out of the PDF and straightened, the amounts highlighted: the proof is on the screen, not behind a click. The latest period is always shown next to the one before it, as in the report: there is no period to choose. The lines of both are accepted together, or opened one by one to take another cell. The facts the report calls alerts are shown here too, on the figures read, accepted or not, the improvements apart from the points to look at; an interim period is compared with the same day a year before.
- **Report** and **Questions** come last; an answer shows the printed line of the amounts it gives, when they are in a statement table; for a notes page, the table that holds them is cut out of the PDF with the titles of its columns, the amounts highlighted (`pipeline/places.py`), because an answer can cite the right page and take the wrong column. The local LLM takes 20 to 30 seconds for an answer and 1 to 3 minutes for a summary, so both run in the background (`ui/background.py`): the screen says what is being done and for how long, stays usable, and keeps the work through a refresh. A summary never replaces what the analyst wrote meanwhile, and the screen says when the accepted figures changed since it was asked for.
- **Company** shows each ratio over the years, one small chart per ratio, from every annual statement of the same company, and lists its documents to open them. A year is often printed twice, in its own statements and in those of the next year: figures the analyst accepted come first, then the most recent document, which restates the year. Interim, consolidated and financial sector documents are listed but left out of the charts, as in the report. Columns are dark when their figures are accepted, light and dashed when they are only read. A company is recognised whatever the letter case, accents, punctuation and legal form of its name; an abbreviation added to the name still makes another company.

Amber has one meaning, the highlighter: where a figure comes from. A failed accounting check is shown above the table of each page it concerns, in the Verify tab: the rule in words, both sides, their difference, and every figure it uses with its page. The page is marked in the list. The cells are not coloured: a rule says that something does not match, not which figure is wrong, and the difference can come from the PDF itself, so the analyst can still accept the figures. The message goes away when a correction makes the rule pass. The same checks confirm the LLM's proposals and feed the evaluation. The screen exists in English and French: every text comes from one table per language (`ui/texts.py`), a test checks that both have the same entries, and the default language is a setting. The interface only talks to the API. It is built with Streamlit to keep the effort on the ML parts (`ui/design.py` holds the look, `.streamlit/config.toml` the theme), and it can be replaced (for example by React) without changing the API, pipeline or database.

## 2. Non-functional requirements

These requirements explain the architecture choices. Where the real figure is unknown, the value is an assumption.

| Question | Answer | Consequence for the architecture |
|---|---|---|
| How many users? | About 5 to 20 credit analysts in one bank, and a few dozen documents per day at most (assumption) | The load is small: one server is enough, with no load balancer and no cache. One worker at up to 10 minutes per document handles about 50 documents in a working day. |
| Read-heavy or write-heavy? | Read-heavy: a document is written once, then its values, ratios, report and notes are read many times | Ratios are calculated on request from the current figures: 13 formulas on a few dozen numbers |
| What data can never be lost? | The figures accepted or chosen by the analyst, their corrections and the reports: this human work cannot be redone automatically. The PDFs are kept too, as the source of every number. | Daily database backup; PDFs kept in a separate volume |
| What latency is acceptable? | PDF processing: under 10 minutes. Opening a page: under 2 seconds. Agent answer: under 30 seconds. | PDF processing runs in a background worker, so the analyst never waits on a frozen screen |
| What does it cost? | No licence or API cost: all tools are open source and the LLM runs locally. The limit is the hardware: a 6 GB GPU holds one ~7B model at a time. | One model at a time; the worker processes documents one by one. Ollama switches between the LLM and the embedding model when needed, which adds a few seconds. In production, the bank would need one GPU server. |

## 3. Main scenario: from upload to review

```mermaid
sequenceDiagram
    actor Analyst
    participant UI as Interface
    participant API
    participant Files as File storage
    participant DB as Database
    participant Worker
    participant LLM

    Analyst->>UI: Upload a PDF
    UI->>API: POST /documents
    API->>Files: Save the PDF
    API->>DB: Create the document and a queued job
    API-->>UI: "Received, processing"
    Worker->>DB: Take the next queued job
    Worker->>Files: Read the PDF
    Worker->>Worker: Read pages, detect statements, parse numbers
    Worker->>LLM: Which field is this unknown label?
    LLM-->>Worker: Field name from the fixed list
    Worker->>DB: Save values, check results, job status
    UI->>API: GET /documents/{id} (status)
    API-->>UI: "Awaiting review"
    Analyst->>UI: Accept the proposed line of each figure, or choose another
```

## 4. Document pipeline

The worker runs these steps for each uploaded document. Each step saves its result, so a failure can be retried from that step.

```mermaid
flowchart TD
    A[1. Ingest] --> B[2. Page type: digital or scanned]
    B --> C[3. Convert: text + tables, OCR for scanned pages]
    C --> D[4. Detect statements]
    D --> E[5. Detect metadata: company, periods, unit, warnings]
    E --> F[6. Turn table rows into values]
    F --> G[7. Automatic checks]
    G --> H{{8. Analyst review}}
    H --> I[9. Ratios + index notes for the agent]
    I --> J[10. Report on request]
```

| # | Step | How | Uses the LLM? |
|---|---|---|---|
| 1 | Ingest | Save the file, compute its hash (detects duplicates), create a document and a job | No |
| 2 | Page type | A page is scanned when it has fewer than 50 characters of text and images cover at least half of it; otherwise it is digital. A page with more text is scanned too when an image covers at least 30% of it and its text holds no amount: GIF Filter prints its assets as a picture under the text of the cover page. Thresholds chosen from the samples: digital pages have at least 15 characters and at most 20% image cover; scanned pages have no text and a full-page image. | No |
| 3 | Convert | On digital pages, the text comes from the PDF's text layer; the pages are classified from it first (the same rules as step 4, which is how classification is measured), and Docling reads the tables of the **statement pages only**, on the GPU: 0.16 s per page instead of 0.76 s on the 19 digital development documents, with the same cells on every statement page and every hand-labelled statement page read (`evaluation/time_page_reading.py`, MLflow experiment `page-reading`). Note pages keep their text; Docling also reads those with a wide table (at least two rows of four amounts), in a step of its own after step 4, so that the agent knows the column of each amount. The pages stored turned by 90 degrees are first copied upright, because Docling reads their letters one by one. If this reading fails, the agent uses the text. Docling extracts text and tables with page positions. Scanned pages that lean are straightened first (`pipeline/straighten.py`), or the labels of a table are put one row away from their amounts; the positions read are turned back to the original page. The OCR leaves out a minus sign printed far from its amount ("-        3 063 371"), which turns a loss into a profit: these dashes are looked for on the page image, in the rows of the tables read (`pipeline/printed_dashes.py`). They go through OCR (engine chosen in the settings: RapidOCR by default, EasyOCR or Tesseract), then the same table models, so both give the same output; on the SFBT scan, the OCR reads all 121 balance sheet numbers right by value, and a full 48-page scan takes about 5 minutes. Its default layout model reads 6 of the 7 sample balance sheets as tables; a page full of numbers where no table was found is read again with a larger layout model, which brings it to 7 of 7. On digital pages, the positions of the characters in the PDF repair the failures of the table model. A table is rebuilt from the rows and the right-aligned amount columns when it was kept as a single cell (the structure model looped on it), when at least 3 printed rows of amounts are in no table, or when at least 3 minus signs are stuck at the end of the column before. Two printed rows merged into one, with their labels or with their amounts, are split, and the cells next to them go to the row printed at their height. Every table, scanned ones included, is then tidied (`pipeline/tidy.py`) so that each printed row is one row of the table: labels and amounts printed on two lines are joined, labels of two rows are separated, words read in the wrong label go back to theirs, notes read with an amount and section titles read beside the labels get their own place. No digit is added, removed or changed; a space lost inside an amount (`29794 950`) is put back only when a printed sum of the table confirms the amount, because the same fault can hide a lost decimal point (Telnet's `-1 375600`). Otherwise the cell text is kept as written; numbers are parsed later. | No |
| 4 | Detect statements | Each page is classified as assets, liabilities, income, cash flow, notes or other. A statement is on the page that shows most of its row labels from the statement type file (at least 4), and on the next page when it continues there; titles alone are not used, because notes repeat them and some statements have none. Lines repeated on most pages (running headers) are ignored. The auditor's report starts with recognizable words ("Rapport général", "Messieurs les actionnaires") or with its heading "Fondement de l'opinion", which also finds a report whose title is damaged by the OCR or printed in the middle of a page. It runs until the next statement, or until notes printed after it ("Notes complémentaires"); the pages before the statements are "other", the rest are notes. Measured with `evaluation/evaluate_statements.py` (see section 9). On the 14 test documents in scope: 499 of 500 pages and 55 of 56 statements on exactly the right pages. These documents are no longer unseen: the wordings and the reports they showed were added to the rules, so the first measure (95% of pages, 57 of 60 statements) says more about a new document. The last miss is a balance sheet pasted as an image on a digital page; the application now reads such a page by OCR, which this measure, made on the saved texts, does not show. | No |
| 5 | Metadata | Company name and period end from the cover page ("La société X publie … ses états financiers arrêtés au 31 décembre 2024"); a name is taken only from a cover layout, otherwise none is given rather than a wrong one. Unit (dinars, thousands, millions) from the statement pages only, because notes can mention other units. Columns from each statement page's header line: every column gets a type (real, adjustment, pro forma, variation) and a period end date; a year alone takes the day and month of the period end; a year that only announces its full date ("2022 Au 31/12/2022") is one column, not two; the column after an adjustment is the pro forma one; a page without a header takes the columns of the page before. Warnings, saved as codes on the document: interim, consolidated, pro forma, financial sector, draft, and the failures the analyst must check (company, period, unit or columns not found, a header that repeats a date). Measured with `evaluation/evaluate_metadata.py`. On the 16 held-out test documents: company 16/16, period 15/15, unit 15/15, columns right on 50 of 60 statement pages, 13 documents fully right. The 3 misses are all flagged by a warning: a header split one word per line, a restated column marked only by "(*)", and an OCR table whose title repeats the date in every cell. | Fallback (planned) |
| 6 | Turn table rows into values | Each table row: the **label** is matched to a standard field with a synonym dictionary, then the local LLM for the labels it does not know: the LLM proposes a field among those still to find, and a proposal becomes a value only when an accounting check confirms it ([decision 004](decisions/004-llm-proposes-checks-confirm.md)); a proposal no check can test is kept as a suggestion for the analyst. A label read as two rows, the first without amounts, is joined when the whole is a known wording ("Total des capitaux propres avant", then "résultat de l'exercice"). Labels are compared after normalization (case, accents, leading signs and trailing marks removed); a note reference in its own cell is not part of the label. A wording used in two sections ("Autres" in assets and in liabilities) is decided by the section title above it, which carries over to the next page; without a section it is left unmatched. The columns of amounts are found in the table (a column of note references is skipped, even without a "Notes" header) and matched to the page's columns from step 5; a variation column gives no value. A field found twice with different values keeps the first and lists the second. Assets are printed gross, then deduction rows ("Moins : amortissements", "Provisions", "Amt/dép."), then the net amount, often on a row without a label; the fields hold the net amount. A statement lists the words that start its deduction rows (`deductions` in the statement type, only on the assets side): after them, the next row gives the field of the group above it (the gross row and any unknown rows under it, such as "Titres mis en équivalence"), and the gross and deduction rows are details of that net amount. When no net row is printed, the gross amount is kept and the deductions are listed; no amount is ever calculated, so the subtotal checks flag it for the analyst. A field can also be split over rows under a heading that names it ("Immobilisations financières", then the rows "Immobilisations financières" and "Autres immobilisations financières", then their total on a row without a label): when the row without a label equals the sum of the group's rows in every column, within the rounding of the printed amounts (one unit per row added), it gives the field's value and the rows are its details. Without such a heading nothing is taken, because a row without a label may total other things than the field. This rule fired on one development document (Poulina) and none of the test documents; development checks went from 194 to 195 of 206, with no wrong value. Before this rule, the gross amounts were taken on most documents: the subtotal checks passed 164 of 207 times on development and 109 of 127 on test; after it, 194 of 206 and 124 of 127, with the key amounts unchanged. Every row that gives no value (unknown label, row without label, unreadable amount, columns that do not fit) is saved in `page.unmatched_rows` for the LLM and the analyst; nothing is dropped silently. Charges may be printed positive or negative: a field marked `expense` in the statement type is turned positive before formulas use it. Measured with `evaluation/evaluate_values.py` on the key amounts (total assets, current liabilities, equity, revenue, net income) of the first real column, written by hand from the PDF pages. Development: 92 of 99 right. Held-out test, measured once: 53 of 71 right with the dictionary alone, and no amount found was wrong; the misses were columns not found by step 5 (10), tables broken by Docling (5) and wordings missing from the dictionary (3). Two test revenues left out by mistake were added later (Elbene, Sotetel), making it 53 of 73; with the LLM step (qwen3:4b, decision 004), 57 of 73, still none wrong. The test documents were later used to repair the table reading, so their score is no longer a held-out one (see [evaluation.md](evaluation.md#repair-of-the-tables-docling-misread)). The **number** is always read by a tested French number parser (`pipeline/numbers.py`): spaces, points or commas between thousands; a decimal comma or point (a separator that appears once is the decimal one, because the dinar has 3 decimals); negatives as `-x`, `(x)` or `<x>`; a dash alone is zero. It refuses rather than guesses: thousands groups must have 3 digits, so two amounts in one cell, or an amount printed with a missing decimal point (`-1 375600` next to `-1 375.600` in the Telnet PDF), raise an error for the analyst instead of becoming a wrong number. On every table cell of the 7 original samples read by Docling, no amount was misread: the cells refused were dates, note references, cells merged by Docling, and 2 amounts misprinted in the PDFs. | Labels only |
| 7 | Checks | Three kinds of check, in `pipeline/checks.py` (pure functions; the step only reads and saves). **Accounting:** the checks of the statement type (below), on each column (period and column type) where all their values are found; a missing optional field counts as zero. **Number in source text:** the printed digits of each value must appear in the text of its page, with any separators between groups but no digit just before or after (even with a separator between them, so the end of a longer number, `372 385` in `49 372 385`, is not taken for it), so a number assembled from pieces of two cells is caught. **Unit:** total assets converted to dinars with the document's unit must fall in a plausible range for a Tunisian company (configured in the statement type), so a unit read wrongly (thousands for dinars) is caught. Each check is saved in `check_result` with its fields and the amounts compared; each value gets a check status: failed when a check on it failed, passed when checks tested it, unchecked otherwise. Measured on the 22 development documents: every value appears in its page (2163 of 2163) and every unit is plausible (45 of 45); 366 of 390 accounting checks pass. The failures are a wrong value (a total liabilities read as 75), consolidated and pro forma statements whose totals include lines the checks do not know, and cash flow sums still to investigate. | No |
| 8 | Review | The document waits for the analyst, ratio by ratio, in the Ratios tab. The analyst chooses a ratio; for each figure it needs, the line the pipeline proposed (dictionary, then LLM) is highlighted in its statement table, its amount darker, next to the PDF page. The analyst accepts all of them at once, or opens one and accepts it, or refuses it and clicks the right cell, whose amount is read from the table by the number parser (never given by the LLM) and replaces it. When the table itself was misread, the analyst corrects the text of its cells (`pipeline/edits.py`): the text read from the PDF is kept in the cell (`printed`), the rows are read again by the same rules without the LLM, only the figures the correction changes are changed, and they wait to be accepted. A text that is no amount is refused in place of an amount. The report marks a corrected figure with a star. Refusing deletes nothing: the LLM can be wrong, so a refused line is always replaced by the line the analyst chooses. A figure accepted once serves every ratio that uses it. A chosen cell is saved as a correction (old value, none for a new figure, new value, reason "line chosen by the analyst"); the value's source becomes "analyst" and the checks run again, so the stored check results stay current. Figures change only once the pipeline is done with the document. There is no document-level validation: an analyst works on figures, and a figure that is not accepted is visible on every ratio that uses it. | No |
| 9 | Ratios + notes | The ratios of every period of the real columns are calculated by code on request (`pipeline/ratios.py`), with the formulas of the statement type, from the current figures; pro forma columns are left out. Only the figures of the statement tables are used, never those of the notes: a ratio whose figure is not in the tables is listed apart with the reason (a company that presents its charges by function prints its depreciation in the notes only, so its EBITDA is not calculated). The screen writes each formula in general words, then with its amounts, and lists every term with its line in the tables, its statement, amount and page. A term that is not found names the closest line, to understand it only: that line is not used in the calculation. Amounts are converted to dinars with the document's unit by one function; when the unit is unknown, the ratios without a unit are still calculated and an amount ratio is not. A missing optional field counts as zero; a ratio whose other fields are missing, or whose divisor is zero, has no value and lists the missing fields. Without a net income line, net income is profit after tax plus extraordinary items. Each ratio comes with a formula version, a fingerprint of its formula and of the derived values it uses. A ratio whose divisor is negative is flagged: with negative equity, a loss gives a positive return on equity. Below the selected ratio and its figures (step 8), the **Ratios** tab lists, for the latest period, every ratio with its value, meaning and formula, the figures it uses with their page, printed text and whether they are accepted, the missing figures and the warnings; a ratio whose figures are all accepted is marked so. The LLM gives no number (decision 003). On the 16 documents of the development database, before any review, 161 of 208 ratios could be calculated; the fields most often missing were cash, operating profit and revenue. The notes pages are split into passages at the note headings ("Note 12 :", "Note N°31 :", "IV.5.", "2.3-", "B.10", "R6 –"), at most about 1,200 characters and never across pages, each with its heading, even when the note started on a page before; running headers and footers (lines without an amount repeated at the top or bottom of most notes pages), page numbers and a page title before the first heading are left out; each passage is embedded with bge-m3 (Ollama) and stored in `note_chunk` with a French full-text index, for the agent's search. Without the embedding model, the passages are stored for search by words and the document is warned. | Embeddings only |
| 10 | Report | On request, from the **accepted** figures only (`report/`): identity, key figures of the latest real period and the previous one with their page, ratios and their change, ratios not verified (a figure not accepted) or not calculable listed apart, and factual alerts with no invented threshold (negative equity, net loss, negative divisor, a ratio that moves by more than 25 %). An alert gives the value of the ratio for both periods and the amounts it is made of, and says whether the change improves the position or weakens it: each ratio states in the configuration if higher or lower is better, and nothing is said when a negative divisor makes it unclear. The ratios use accepted figures only, but whether a statement prints its charges as negative amounts is found from every figure read, as on the screen. When the previous figures are in the document but not accepted, the report says that the comparison is not possible and names the ratios, never "no alert", and the Report tab says it before the summary is written. The summary is written by the local LLM with placeholders such as `{return_on_equity}` and the code puts the values in; a draft with a digit, an unknown placeholder, a loan recommendation, a contradiction or a change that was not compared is refused, asked again once, then left to the analyst ([decision 006](decisions/006-summary-with-placeholders.md)). The analyst edits it, then the PDF is made with ReportLab and kept. Interim, consolidated and financial sector documents get no report (decision 001). Points from the notes come with the agent. Never a loan recommendation. | Summary only |

**Key rule:** the LLM never produces a number. It only decides *which field a label means*. Numbers come from the document through code, which removes the main hallucination risk. See [decision 003](decisions/003-llm-maps-labels-code-reads-numbers.md).

**Statement types are configuration.** Each statement type (non-financial company today; bank and insurer later) is a configuration file listing its fields, the synonyms of each field, the accounting checks and the ratios. Adding a type means adding a file, not changing the pipeline ([decision 001](decisions/001-version-1-scope.md)).

The files live in `src/credit_risk/statement_types/` and are validated when loaded: every formula may only use known fields with `+ - * /`, ids are unique, and a wording belongs to one field per section. The non-financial type (`non_financial.yaml`) holds:

- **Fields:** 74 main lines over the 4 statements (balance sheet assets, balance sheet equity and liabilities, income statement, cash flow statement), grouped by section. Synonyms are only unique within a section, because the same wording can change meaning: "Autres passifs financiers" is a non-current liability in some statements and a current one in others. On the 7 sample statements, every field a ratio needs is found in at least 6 of them (the seventh has no cash flow statement).
- **Derived values** that Tunisian statements do not print: EBITDA (operating profit + depreciation and provisions), financial debt, net debt and simplified cash earnings (CAF).
- **17 accounting checks:** the balance sheet balances, totals add up, the gross margin and the operating profit add up (charges by nature or by function), the profit after tax and the net income add up (with the associates and the minority interests in the consolidated statements that print them after the tax), net income is the same in the balance sheet and the income statement, and cash flows add up to the change in cash. Each has a tolerance of 1 dinar for rounding printed in the statements.
- **Required fields:** the totals most ratios use (total assets, total equity and liabilities, equity, current assets, current liabilities, revenue, net income); the screen counts those still missing.
- **Unit check:** the plausible range of total assets in dinars (1 million to 10 billion; the 37 sample documents range from 7.3 million to 1.33 billion).
- **13 ratios** in three families chosen from common credit analysis practice:
  - **liquidity:** current, quick and cash ratios, and working capital;
  - **solvency and debt:** equity ratio, gearing, net debt / EBITDA, interest coverage and repayment capacity;
  - **profitability:** EBITDA margin, operating margin, ROE and ROA.

  Two limits are documented in the file. Interest coverage uses *net* financial expenses, the only figure the statements give, so it is slightly optimistic. The CAF is simplified.

## 5. Background processing

Reading a scanned document can take several minutes, so uploads do not wait for the pipeline:

1. The API saves the file, creates a row in the `job` table and answers immediately.
2. The worker takes the next queued job and runs the pipeline, updating the status at each step. Row locking ensures two workers never take the same job.
3. The interface shows the status to the analyst.

The job queue is a PostgreSQL table, not a separate message broker, to keep the number of components low. It can be replaced by a dedicated queue (Redis, RabbitMQ) if volume grows. No workflow orchestrator such as Airflow is used: the work is one job per upload, not a scheduled batch ([decision 005](decisions/005-no-orchestrator-monitoring-in-database.md)).

**Document statuses**

```mermaid
stateDiagram-v2
    [*] --> Queued: upload
    Queued --> Processing: worker takes the job
    Processing --> AwaitingReview: pipeline steps 1-7 done
    Processing --> Failed: unrecoverable error
    Failed --> Queued: retry
    AwaitingReview --> Reported: report generated from the accepted figures
```

## 6. Data model

```mermaid
erDiagram
    COMPANY ||--o{ DOCUMENT : has
    DOCUMENT ||--o{ PAGE : contains
    DOCUMENT ||--o{ EXTRACTED_VALUE : produces
    DOCUMENT ||--o{ CHECK_RESULT : "checked by"
    EXTRACTED_VALUE ||--o{ CORRECTION : "corrected by"
    DOCUMENT ||--o{ NOTE_CHUNK : "notes split into"
    DOCUMENT ||--o{ JOB : "processed by"
    JOB ||--o{ STEP_RUN : records
    DOCUMENT ||--o{ REPORT : "reported in"
```

| Table | Main content |
|---|---|
| `company` | Name, sector, statement type |
| `document` | Company, file path, file hash, period end, fiscal year, unit, warnings, status |
| `page` | Page number, digital or scanned, text, detected statement type, raw tables, columns (type and period of each column of numbers), unmatched rows (label, amounts, reason, section, field suggested by the LLM) |
| `extracted_value` | Field, period, column type, value, raw text, page, position, source (rule, LLM or analyst), check status, accepted by the analyst. The value is stored as printed in the PDF, in the document's unit (`document.unit`), so that it can be found in its page and compared with the PDF by the analyst; amounts are converted to dinars by one function when ratios and reports are computed. A wrong unit is then corrected once, on the document. |
| `check_result` | Check, period, column type, fields tested, passed or not, detail (amounts compared, raw text, unit). One row per check and column; confirms the LLM's proposals and is a monitoring signal, not shown on the review screen |
| `correction` | Old value, new value, reason, time |
| `report` | Language, summary, who wrote it (LLM or analyst), model, path of the PDF file, time. Kept: a report may have been sent to the committee |
| `note_chunk` | Heading, text, page, embedding vector (bge-m3, 1024 dimensions), French full-text index |
| `job` / `step_run` | Pipeline status, duration of each step, errors (used by monitoring) |

## 7. API

A REST API. Request and response formats are validated with Pydantic.

| Method and path | Purpose |
|---|---|
| `POST /documents` | Upload a PDF, start processing |
| `GET /documents` | All documents, the most recent first |
| `GET /documents/{id}` | Status, progress of the processing, metadata, warnings, number of pages, required fields still missing |
| `DELETE /documents/{id}` | Delete a document, its file and its results; refused while it is being processed |
| `GET /documents/{id}/file` | The PDF as uploaded, for the viewer |
| `GET /documents/{id}/pages` | Every page: scanned or digital, what it holds, number of tables, columns of amounts |
| `GET /documents/{id}/pages/{n}` | A page as Docling read it: text and raw tables |
| `GET /documents/{id}/pages/{n}/image` | A page as an image, to compare the values with the PDF |
| `GET /documents/{id}/statements` | The statement pages with their tables as extracted; each cell linked to the value read from it (with the number read), or the reason it gave none |
| `GET /documents/{id}/values` | Extracted values with source, position on the page, check status and the failed checks |
| `POST /values/{id}/accept` | The analyst accepts the line proposed for a figure |
| `PUT /documents/{id}/figures` | The analyst chooses the table cell (page, table, row, column) that gives a figure for a period; its amount is read by the number parser; the checks run again |
| `GET /documents/{id}/ratios` | The ratios of each real period, calculated on request from the current figures: value, name, family, unit, meaning, formula, the fields it needs, the figures found with their page, printed text and whether they are accepted, missing fields, warnings, formula version |
| `POST /documents/{id}/summary` | A summary draft of the local LLM, values put in by code, with the problems of a refused draft; not saved |
| `POST /documents/{id}/questions/followed` | The same answer, preceded by the steps of the agent, one JSON object per line; the screen uses this one |
| `POST /documents/{id}/questions` | The agent's checked answer to one question, with the pages it cites and whether it uses figures not accepted yet; each question stands alone, nothing is saved |
| `POST /documents/{id}/reports` | Make the PDF report from the accepted figures and the summary kept by the analyst; refused for documents out of scope |
| `GET /documents/{id}/reports` | The reports made for a document |
| `GET /reports/{id}/file` | A report's PDF |
| `GET /companies/{id}` | The documents of a company and its ratios over the years, each value with its document and whether its figures are accepted |
| `POST /agent/ask` | Ask the agent a question about a document or company |
| `GET /metrics` | Monitoring: time and failures of each step, each document (time, checks, corrections, errors) and each kind of LLM call |

## 8. AI agent

The agent is the local LLM plus a small set of tools it can call. It is built with **LangGraph**, because the agent loops between reasoning and tool calls until it can answer, which a linear chain does not model. **LangChain** components provide the connections to Ollama and to pgvector.

```mermaid
flowchart LR
    Q[Question] --> T[LLM decides]
    T -- needs data --> C[Call a tool]
    C --> T
    T -- enough data --> A[Answer with sources]
```

| Tool | Returns |
|---|---|
| `get_values` | The figures of the document's real columns (pro forma left out), for the asked fields and period: as printed, in dinars, with their page and whether the analyst accepted them; the asked fields not found are listed |
| `get_ratios` | The ratios of each real period, calculated by code from the current figures and written as text ("1,20x", "15,6 %"), with the previous period's value, the change (in points for a percentage, relative otherwise), the figures used with their page, and why a ratio has no value |
| `search_notes` | The 5 most relevant note passages, with their heading and page, and before them the 2 with a row of amounts that the question names (`agent/rows.py`): a table of amounts has little meaning to search by, but its rows have names. When the topic of the question already names its note (stocks, loans, commitments), no row is searched. In the tables of scanned pages, the name and year of its column are written beside each amount (`agent/columns.py`), also when the table was cut and its header is in another passage. In digital PDFs, the same is done for the rows of the wide tables the pipeline read (`agent/note_tables.py`). Search by meaning (cosine distance in pgvector) was measured better than by words or hybrid (see [evaluation](evaluation.md#search-of-the-notes)); without the question's embedding, PostgreSQL French full-text search. This is the retrieval (RAG) part of the agent. |

The tools are plain functions (`agent/tools.py`); every fact they return carries its document and page. A wrong argument (an unknown field, ratio or period) gives the LLM a message listing what it can ask instead.

An analyst's words are not always those of the notes ("protections accordées aux prêteurs" for "engagements hors bilan"). For the usual topics (`agent/vocabulary.py`), the code adds the accounting words to the search, always gives the notes with a matching heading and the lines of the document with certain words, and reminds the LLM how to read the note. Code also checks the meaning of an answer (`agent/meaning.py`), for example a commitment received given as one granted.

Unlike the report, the agent also uses figures the analyst has not accepted yet, so that it helps during the review: each such figure, and each ratio using one, is marked as not verified, and the answer must say so. The report stays limited to accepted figures.

The agent only answers from tool results and cites the page of every fact it uses. It never calculates figures itself: amounts, ratios and changes reach it already written by code (decision 003). Every agent run is traced in MLflow.

Code checks each answer before the analyst sees it (`agent/graph.py`): every number and page comes from a tool result, a negative figure of the statements keeps its sign, a change is given in its unit, and no loan decision is recommended. A refused answer is asked again once, then the analyst is told that no checked answer could be written. The **Questions** tab shows the answers with their pages and, told by code, whether they use figures not accepted yet. Questions are independent: the agent has no memory of the ones before, which is how it was measured. The application and the evaluation build the agent in one place (`agent/local.py`). When the pipeline did not read a figure that was asked, the code answers that it was not found automatically and may be in the PDF: the LLM alone said that it was not in the document, which can be false.

## 9. Quality: evaluation and monitoring

| | Evaluation (before release) | Monitoring (during use) |
|---|---|---|
| Question | How good is the system? | Is it still working well? |
| Data | Test set of hand-checked documents | Real documents processed |
| Measures | Field accuracy (digital vs scanned, dictionary vs LLM mappings), statement detection accuracy | Analyst correction rate, failed checks, step durations, LLM errors |
| Tools | Evaluation scripts, results and settings tracked in MLflow ([evaluation.md](evaluation.md)) | `job`, `step_run` and `correction` tables shown on the monitoring page |

The monitoring page opens from the top of the screen, apart from the documents. It shows the share of failed documents, the time per page, the share of failed checks, the correction rate (figures corrected out of the figures accepted) and the documents read while the LLM did not answer, then the time of each step, the time and failures of each kind of LLM call (read from the MLflow traces, without their texts; the page still opens when MLflow is stopped), and one line per document, the latest processed first.

Documents that monitoring reveals as problematic are added to the test set, so evaluation keeps covering real failures.

**Evaluation documents** (`evaluation/documents.yaml`): 38 public statements of Tunisian listed companies, with what each page holds written by hand from the PDF pages. The PDFs stay out of git.

| | Development | Test |
|---|---|---|
| Use | Looked at to design and fix the rules | Measured only; never used to change a rule |
| Documents | 7 original samples + 15 collected = 22 | 16 collected |
| Scanned | 2 (one full, one partial) | 2 (partial) |
| Out of scope, kept to check they are flagged later | an Arabic statement | a leasing company |

The collected documents were split at random before any measurement, half and half within each kind (digital, scanned, interim or consolidated, out of scope), with a fixed seed (`evaluation/split_documents.py`). A document that fails is never moved from test to development: that would leave only easy documents in the test set and inflate its score.

**Simulated scans** (`evaluation/simulate_scans.py`). Real scans are rare in the public documents, so the digital evaluation documents are also turned into scans: each page is rendered as an image and degraded (rotation, blur, noise, paper tint, specks, JPEG compression) at three levels, with a fixed seed per page. The digital ground truth then measures the scanned path too. The scanned pages are read with RapidOCR.

Realism check (`evaluation/check_simulated_scans.py`): the SFBT and Telnet statements exist both as real scans and as PDFs, so the amount cells of their statement tables are compared with the PDF tables.

| Version | Amount cells read right (SFBT + Telnet) |
|---|---|
| Real scan | 393/396 (99%) |
| Simulated « medium » | 388/396 (98%) |
| Simulated « clean » | 358/396 (90%) |
| Simulated « poor » | 80/396 (20%) |

The « medium » level is the closest to the real scans, so it is the reference level. Results on the 19 development documents with key values:

| Version | Key values right | Wrong | Ratio fields found | Checks passed |
|---|---|---|---|---|
| Digital | 83/90 | 0 | | |
| Simulated « medium » | 81/90 | 1 | 199/228 | 111/118 |
| Simulated « clean » | 64/90 | 1 | 164/228 | 85/90 |

- « clean » does worse than « medium »: on sharp images the OCR drops the thin space inside some amounts (`1 620798.492`), and the parser then refuses them. These values are missing, not wrong.
- « poor » was not measured end to end. Its tables collapse into one cell: the table structure model reaches its decoding limit. Such pages need another reader (compared in the OCR engine comparison).
- The one wrong value is a net loss read as a profit: the minus sign is printed in its own column and the OCR drops it. The balance-sheet check passed because the equity result lost its sign too (issue #65).

## 10. Delivery

| Need | Tool |
|---|---|
| One-command start | `docker compose up`: interface, API, worker, PostgreSQL, MLflow. A `migrate` container updates the tables first; the API and the worker wait for it. Ollama runs on the host to use the GPU directly. Two images: one for the API and the worker, with the reading models inside so that nothing is downloaded at run time, and a lighter one for the interface. The library versions are fixed (`docker/constraints.txt`), because another version of a reading model can read a page differently. PyTorch uses the processor by default, the GPU with `docker-compose.gpu.yml`. The ports are open to the machine only: the application has no login. |
| Automatic tests (CI) | GitHub Actions: code style and unit tests on every push. The LLM-based evaluation runs locally, because the CI machines have no GPU. |
| Automatic packaging (CD) | GitHub Actions: on every merge into `main`, once the checks pass, build the Docker images (one for the API and the worker, one for the interface) and publish them to GitHub Container Registry, tagged with the commit and `latest`. `docker-compose.published.yml` runs them without building. The GPU image is built on the machine that has the GPU: it is three times larger. |
| Data versioning | DVC: `data.dvc` holds the fingerprint of the evaluation documents (public statements and simulated scans), and every evaluation run in MLflow carries it as the tag `data_version`. The documents themselves are on the machine only, not in the repository |

## 11. Failure handling

| Failure | Behavior |
|---|---|
| OCR fails on a page | Page flagged, the rest of the document continues |
| A statement is not found | Document marked incomplete; the analyst sees which statement is missing |
| The LLM is unavailable or returns invalid output | Retry, then leave the label unmapped and flag it for the analyst |
| A check fails | Stored with the values involved; an LLM proposal it tested is not kept; not shown on the review screen |
| The worker stops during a job | A job still running after 30 minutes returns to the queue and restarts from the last completed step; after 3 attempts it is marked failed |
| Data loss (disk failure, accidental delete) | Daily database backup with `pg_dump`; PDFs kept in a separate volume |

## 12. Scaling (not built, by design)

Version 1 runs on one machine. With more volume:

- run several workers in parallel (the job table already supports it);
- move the LLM to a GPU server with a high-throughput server such as vLLM (same API style as Ollama);
- move files to object storage (S3 or MinIO).

None of these require changes to the pipeline steps.

## 13. Key decisions

| Decision | Summary |
|---|---|
| [001 – Version 1 scope](decisions/001-version-1-scope.md) | Annual, individual statements of non-financial companies; pro forma labeled; statement types as configuration |
| [002 – PostgreSQL with pgvector](decisions/002-postgresql-with-pgvector.md) | One database for structured data, vector search and the job queue |
| [003 – The LLM maps labels; code reads numbers](decisions/003-llm-maps-labels-code-reads-numbers.md) | Hallucinated figures are impossible by design |
| [004 – The LLM proposes a field; the checks confirm it](decisions/004-llm-proposes-checks-confirm.md) | A wrong LLM mapping cannot become a value unless it agrees with the rest of the statement |
| [005 – No orchestrator; monitoring from the database and MLflow](decisions/005-no-orchestrator-monitoring-in-database.md) | One job per upload needs a queue, not Airflow; the correction rate measures extraction quality in use |
| [006 – The summary is written with placeholders](decisions/006-summary-with-placeholders.md) | The LLM writes the words, the code writes the numbers; a draft that breaks a rule is refused |
| Streamlit interface | Effort stays on the ML parts; replaceable because it only talks to the API |
| LangGraph agent | The agent loops between reasoning and tools |
| MLflow for tracking and tracing | One local tool for experiments and LLM traces; no document leaves the machine |
