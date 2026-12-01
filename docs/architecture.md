# Architecture

This document describes **how** the system is built. What it must do is in the [scope](scope.md); why each major choice was made is in the [decision records](decisions/).

**Contents**

1. [Overview](#1-overview): the components and their roles
2. [Main scenario](#2-main-scenario-from-upload-to-review): what happens when an analyst uploads a document
3. [Document pipeline](#3-document-pipeline): the processing steps
4. [Background processing](#4-background-processing): jobs and document statuses
5. [Data model](#5-data-model): what is stored
6. [API](#6-api): how the interface talks to the system
7. [AI agent](#7-ai-agent): questions on figures and notes
8. [Quality](#8-quality-evaluation-and-monitoring): evaluation and monitoring
9. [Delivery](#9-delivery): Docker, CI/CD, data versioning
10. [Failure handling](#10-failure-handling)
11. [Scaling](#11-scaling-not-built-by-design)
12. [Key decisions](#12-key-decisions)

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
| Web interface | Upload, review and validation screen, ratios, agent chat, company page, monitoring page | Streamlit |
| API | Single entry point: receives uploads, serves data, runs the agent, generates reports | FastAPI |
| Pipeline worker | Processes documents in the background (reading, OCR and extraction take minutes) | Python process |
| Database | Companies, documents, extracted values, corrections, ratios, notes for search, jobs, metrics | PostgreSQL + pgvector |
| File storage | Original PDFs and generated reports. The database stores only their path. | Folder mounted as a Docker volume |
| Local LLM | Maps unknown labels to fields, answers agent questions, writes the report summary; also embeddings | Ollama |
| Experiment tracking | Evaluation runs and LLM call traces | MLflow |

The interface only talks to the API. It is built with Streamlit to keep the effort on the ML parts, and it can be replaced (for example by React) without changing the API, pipeline or database.

## 2. Main scenario: from upload to review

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
    Analyst->>UI: Review, correct, validate
```

## 3. Document pipeline

The worker runs these steps for each uploaded document. Each step saves its result, so a failure can be retried from that step.

```mermaid
flowchart TD
    A[1. Ingest] --> B[2. Page type: digital or scanned]
    B --> C[3. Convert: text + tables, OCR for scanned pages]
    C --> D[4. Detect statements]
    D --> E[5. Detect metadata: company, periods, unit, warnings]
    E --> F[6. Extract values]
    F --> G[7. Automatic checks]
    G --> H{{8. Analyst review}}
    H --> I[9. Ratios + index notes for the agent]
    I --> J[10. Report on request]
```

| # | Step | How | Uses the LLM? |
|---|---|---|---|
| 1 | Ingest | Save the file, compute its hash (detects duplicates), create a document and a job | No |
| 2 | Page type | A page with a usable text layer is digital; otherwise it is scanned | No |
| 3 | Convert | Docling extracts text and tables with page positions; OCR in French for scanned pages | No |
| 4 | Detect statements | Keyword rules classify each page (assets, liabilities, income, cash flow, notes, other); the LLM only decides unclear pages | Fallback only |
| 5 | Metadata | Company name, period end dates, unit (DT, thousands, millions), column types (real / adjustment / pro forma). Warnings for interim, consolidated or financial-sector documents. | Fallback only |
| 6 | Extract values | Each table row: the **label** is matched to a standard field with a synonym dictionary, then the LLM for unknown labels. The **number** is always read by a tested French number parser. | Labels only |
| 7 | Checks | Totals add up; assets = equity + liabilities; each number appears in the source text; unit sanity. Failed values are flagged. | No |
| 8 | Review | The document waits for the analyst. Corrections are saved with the old value, new value and reason. | No |
| 9 | Ratios + notes | Ratios calculated by code from validated real figures. Notes are split into chunks, embedded and stored for the agent. | Embeddings only |
| 10 | Report | Figures, ratios, alerts and agent findings put into a PDF; the summary is written by the LLM from validated numbers and editable by the analyst | Summary only |

**Key rule:** the LLM never produces a number. It only decides *which field a label means*. Numbers come from the document through code, which removes the main hallucination risk. See [decision 003](decisions/003-llm-maps-labels-code-reads-numbers.md).

**Statement types are configuration.** Each statement type (non-financial company today; bank and insurer later) is a configuration file listing its fields, the synonyms of each field, the accounting checks and the ratios. Adding a type means adding a file, not changing the pipeline ([decision 001](decisions/001-version-1-scope.md)).

## 4. Background processing

Reading a scanned document can take several minutes, so uploads do not wait for the pipeline:

1. The API saves the file, creates a row in the `job` table and answers immediately.
2. The worker takes the next queued job and runs the pipeline, updating the status at each step. Row locking ensures two workers never take the same job.
3. The interface shows the status to the analyst.

The job queue is a PostgreSQL table, not a separate message broker, to keep the number of components low. It can be replaced by a dedicated queue (Redis, RabbitMQ) if volume grows.

**Document statuses**

```mermaid
stateDiagram-v2
    [*] --> Queued: upload
    Queued --> Processing: worker takes the job
    Processing --> AwaitingReview: pipeline steps 1-7 done
    Processing --> Failed: unrecoverable error
    Failed --> Queued: retry
    AwaitingReview --> Validated: analyst validates
    Validated --> Reported: report generated
```

## 5. Data model

```mermaid
erDiagram
    COMPANY ||--o{ DOCUMENT : has
    DOCUMENT ||--o{ PAGE : contains
    DOCUMENT ||--o{ EXTRACTED_VALUE : produces
    EXTRACTED_VALUE ||--o{ CORRECTION : "corrected by"
    DOCUMENT ||--o{ RATIO : "used for"
    DOCUMENT ||--o{ NOTE_CHUNK : "notes split into"
    DOCUMENT ||--o{ JOB : "processed by"
    JOB ||--o{ STEP_RUN : records
```

| Table | Main content |
|---|---|
| `company` | Name, sector, statement type |
| `document` | Company, file path, file hash, fiscal year, unit, warnings, status |
| `page` | Page number, digital or scanned, detected statement type, raw tables |
| `extracted_value` | Field, period, column type, value, raw text, page, position, source (rule or LLM), check status |
| `correction` | Old value, new value, reason, time |
| `ratio` | Ratio name, period, value, formula version |
| `note_chunk` | Text, page, embedding vector |
| `job` / `step_run` | Pipeline status, duration of each step, errors (used by monitoring) |

## 6. API

A REST API. Request and response formats are validated with Pydantic.

| Method and path | Purpose |
|---|---|
| `POST /documents` | Upload a PDF, start processing |
| `GET /documents/{id}` | Status, metadata, warnings |
| `GET /documents/{id}/values` | Extracted values with source and check status |
| `PATCH /values/{id}` | Analyst correction |
| `POST /documents/{id}/validate` | Analyst validation; triggers ratios and note indexing |
| `GET /documents/{id}/ratios` | Calculated ratios |
| `POST /documents/{id}/report` | Generate the PDF report |
| `GET /companies/{id}` | Company page: documents and ratio trends |
| `POST /agent/ask` | Ask the agent a question about a document or company |
| `GET /metrics` | Monitoring data |

## 7. AI agent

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
| `get_values` | Validated figures for a company and period |
| `get_ratios` | Calculated ratios and their change between periods |
| `search_notes` | The most relevant note passages (vector search in pgvector), with page numbers. This is the retrieval (RAG) part of the agent. |

The agent only answers from tool results and cites the page of every fact it uses from the notes. It never calculates figures itself. Every agent run is traced in MLflow.

## 8. Quality: evaluation and monitoring

| | Evaluation (before release) | Monitoring (during use) |
|---|---|---|
| Question | How good is the system? | Is it still working well? |
| Data | Test set of hand-checked documents | Real documents processed |
| Measures | Field accuracy (digital vs scanned, dictionary vs LLM mappings), statement detection accuracy | Analyst correction rate, failed checks, step durations, LLM errors |
| Tools | Evaluation script, results and settings tracked in MLflow | `job`, `step_run` and `correction` tables shown on the monitoring page |

Documents that monitoring reveals as problematic are added to the test set, so evaluation keeps covering real failures.

## 9. Delivery

| Need | Tool |
|---|---|
| One-command start | Docker Compose: interface, API, worker, PostgreSQL, MLflow. Ollama runs on the host to use the GPU directly. |
| Automatic tests (CI) | GitHub Actions: code style and unit tests on every push. The LLM-based evaluation runs locally, because the CI machines have no GPU. |
| Automatic packaging (CD) | GitHub Actions: on every merge into `main`, build the Docker images of the API, worker and interface and publish them to GitHub Container Registry, tagged with the commit. Anyone can run the latest version without building it. |
| Data versioning | DVC for the test set and sample documents |

## 10. Failure handling

| Failure | Behavior |
|---|---|
| OCR fails on a page | Page flagged, the rest of the document continues |
| A statement is not found | Document marked incomplete; the analyst sees which statement is missing |
| The LLM is unavailable or returns invalid output | Retry, then leave the label unmapped and flag it for the analyst |
| A check fails | The values involved are flagged; validation stays possible after review |
| The worker stops during a job | The job returns to the queue and restarts from the last completed step |

## 11. Scaling (not built, by design)

Version 1 runs on one machine. With more volume:

- run several workers in parallel (the job table already supports it);
- move the LLM to a GPU server with a high-throughput server such as vLLM (same API style as Ollama);
- move files to object storage (S3 or MinIO).

None of these require changes to the pipeline steps.

## 12. Key decisions

| Decision | Summary |
|---|---|
| [001 – Version 1 scope](decisions/001-version-1-scope.md) | Annual, individual statements of non-financial companies; pro forma labeled; statement types as configuration |
| [002 – PostgreSQL with pgvector](decisions/002-postgresql-with-pgvector.md) | One database for structured data, vector search and the job queue |
| [003 – The LLM maps labels; code reads numbers](decisions/003-llm-maps-labels-code-reads-numbers.md) | Hallucinated figures are impossible by design |
| Streamlit interface | Effort stays on the ML parts; replaceable because it only talks to the API |
| LangGraph agent | The agent loops between reasoning and tools |
| MLflow for tracking and tracing | One local tool for experiments and LLM traces; no document leaves the machine |
