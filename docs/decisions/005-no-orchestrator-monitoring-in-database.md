# 005 – No workflow orchestrator; monitoring from the database and MLflow

- **Status:** Accepted

## Context

Two operational questions:

1. **Running the pipeline.** Each uploaded document goes through the same steps (check the file, detect page types, read digital and scanned pages, detect statements and metadata, map values). Work starts when an analyst uploads a document, one job per document. Nothing has to run on a schedule.
2. **Watching the system in use.** The team needs to know whether jobs fail, which steps are slow, whether the LLM calls work, and whether extraction keeps working on new documents.

The system runs on one laptop (6 GB GPU) with Docker Compose. Every extra service costs memory and has to be started, configured and kept up to date.

## Decision

**No workflow orchestrator.** The pipeline runs in the worker, which takes jobs from the PostgreSQL `job` table ([decision 002](002-postgresql-with-pgvector.md)) and records each step in the `step_run` table: status, duration, error. Retries are a status change of the job.

**Monitoring from data the system already writes:**

| What is watched | Source | Where it is shown |
|---|---|---|
| Failed jobs, step durations, OCR and LLM errors | `job` and `step_run` tables | Monitoring page of the interface |
| LLM calls: question, answer, latency, model | MLflow tracing | MLflow interface |
| Extraction quality in use | Analyst corrections (`correction` table) and failed accounting checks | Monitoring page |

The **analyst correction rate** is the measure of extraction quality in use: every correction is a measured extraction error. When it rises, or when checks fail more often, on a kind of document, those documents are added to the evaluation set.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Apache Airflow | Built for scheduled batch pipelines described as graphs of tasks. The work here is one job per upload, started by an event, which the database queue already handles. Airflow would add a scheduler, a web server and its own database, three services for nothing the worker does not already do. |
| Prefect, Dagster | Lighter than Airflow, but the same reason: no scheduled or multi-dataset workflow to orchestrate. |
| Evidently (data drift) | Compares the distribution of each column of tabular model inputs between a reference period and production. The inputs here are documents, not feature columns; a changed layout or wording does not show as a column whose distribution moves. The correction rate and failed checks measure the effect of such changes directly. |
| Prometheus and Grafana | The standard for infrastructure metrics and dashboards. At this volume (a few documents a day), they would repeat what the monitoring page shows from the `step_run` table, with two more services to run. |

## Consequences

- No extra service: the database, the worker and MLflow are enough.
- Every step's duration and error is queryable with SQL, and the same tables feed the monitoring page.
- A scheduled job (for example, re-running the evaluation every night, or collecting newly published statements) would be the point to add an orchestrator such as Airflow or Prefect.
- If volume grew, per-document features (share of scanned pages, unknown labels, failed checks, corrections) could be computed and watched with a drift tool such as Evidently, and step metrics exported to Prometheus.
