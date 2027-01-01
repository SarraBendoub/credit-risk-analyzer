"""Is the system still working well? Measured on what it already writes: the jobs and their
steps, the checks, the analyst's corrections, and the traces of the LLM calls."""

import logging
from collections import defaultdict
from datetime import datetime
from statistics import median

from mlflow import MlflowClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk import tracing
from credit_risk.db.models import (
    CheckResult,
    Company,
    Correction,
    Document,
    ExtractedValue,
    Job,
    Page,
    StepRun,
)
from credit_risk.pipeline.steps import LLM_UNAVAILABLE, NOTES_NOT_EMBEDDED, STEPS

NOTHING_TO_DO = 0.01  # seconds
LLM_CALLS = 500  # the latest calls looked at

log = logging.getLogger(__name__)


class StepMetrics(BaseModel):
    step: str
    runs: int
    failed: int
    median_seconds: float | None
    longest_seconds: float | None


class DocumentMetrics(BaseModel):
    """The latest processing of a document, and what the checks and the analyst found."""

    id: int
    company: str | None
    status: str
    pages: int
    scanned_pages: int
    processed_at: datetime | None
    seconds: float | None
    error: str | None
    checks: int
    checks_failed: int
    accepted: int
    corrected: int
    llm_problems: list[str]


class LlmMetrics(BaseModel):
    call: str
    calls: int
    failed: int
    median_seconds: float
    longest_seconds: float


class Metrics(BaseModel):
    documents: list[DocumentMetrics]
    steps: list[StepMetrics]
    # None when MLflow, which keeps the traces of the calls, does not answer.
    llm: list[LlmMetrics] | None


def step_metrics(session: Session) -> list[StepMetrics]:
    """How long each step takes and how often it fails, over every job, in the order of the
    pipeline. A step with nothing to do (no scanned page to read) is not counted: it would
    hide how long the step takes when it works."""
    seconds: dict[str, list[float]] = defaultdict(list)
    failed: dict[str, int] = defaultdict(int)
    for step, status, duration in session.execute(
        select(StepRun.step, StepRun.status, StepRun.duration_seconds).where(
            StepRun.status.in_(["done", "failed"])
        )
    ):
        if status == "failed":
            failed[step] += 1
        elif duration is not None and duration >= NOTHING_TO_DO:
            seconds[step].append(duration)
    return [
        StepMetrics(
            step=name,
            runs=len(seconds[name]) + failed[name],
            failed=failed[name],
            median_seconds=median(seconds[name]) if seconds[name] else None,
            longest_seconds=max(seconds[name], default=None),
        )
        for name, _ in STEPS
        if name in seconds or name in failed
    ]


def document_metrics(session: Session) -> list[DocumentMetrics]:
    """One line for each document, the latest processed first."""

    def by_document(query) -> dict[int, tuple]:
        return {row[0]: tuple(row[1:]) for row in session.execute(query)}

    pages = by_document(
        select(Page.document_id, func.count(), func.count().filter(Page.is_scanned)).group_by(
            Page.document_id
        )
    )
    checks = by_document(
        select(
            CheckResult.document_id, func.count(), func.count().filter(~CheckResult.passed)
        ).group_by(CheckResult.document_id)
    )
    figures = by_document(
        select(
            ExtractedValue.document_id,
            func.count(ExtractedValue.id.distinct()).filter(ExtractedValue.accepted),
            func.count(Correction.extracted_value_id.distinct()),
        )
        .outerjoin(Correction, Correction.extracted_value_id == ExtractedValue.id)
        .group_by(ExtractedValue.document_id)
    )
    latest_job = select(func.max(Job.id)).group_by(Job.document_id)
    seconds = by_document(
        select(Job.document_id, func.sum(StepRun.duration_seconds))
        .join(StepRun, StepRun.job_id == Job.id)
        .where(Job.id.in_(latest_job))
        .group_by(Job.document_id)
    )
    rows = session.execute(
        select(Document, Company.name, Job.finished_at, Job.error)
        .outerjoin(Company, Company.id == Document.company_id)
        .outerjoin(Job, (Job.document_id == Document.id) & Job.id.in_(latest_job))
        .order_by(Job.finished_at.desc().nulls_first(), Document.id.desc())
    )
    found = []
    for document, company, finished_at, error in rows:
        page_count, scanned = pages.get(document.id, (0, 0))
        check_count, check_failed = checks.get(document.id, (0, 0))
        accepted, corrected = figures.get(document.id, (0, 0))
        found.append(
            DocumentMetrics(
                id=document.id,
                company=company,
                status=document.status,
                pages=page_count,
                scanned_pages=scanned,
                processed_at=finished_at,
                seconds=seconds.get(document.id, (None,))[0],
                error=error,
                checks=check_count,
                checks_failed=check_failed,
                accepted=accepted,
                corrected=corrected,
                llm_problems=[
                    warning
                    for warning in document.warnings or []
                    if warning in (LLM_UNAVAILABLE, NOTES_NOT_EMBEDDED)
                ],
            )
        )
    return found


def llm_metrics() -> list[LlmMetrics] | None:
    """How long the local LLM takes for each kind of call, and how often a call fails, over
    its latest calls. Only the time and the state are asked for, never the texts."""
    if not tracing.start_tracing():
        return None
    try:
        client = MlflowClient()
        experiment = client.get_experiment_by_name(tracing.EXPERIMENT)
        calls, token = [], None
        while len(calls) < LLM_CALLS:
            page = client.search_traces(
                locations=[experiment.experiment_id],
                max_results=100,
                page_token=token,
                include_spans=False,
            )
            calls += [trace.info for trace in page]
            token = page.token
            if not token:
                break
    except Exception as error:  # monitoring must not fail with the service it watches
        log.warning("The traces of the LLM calls cannot be read: %s", error)
        return None
    kinds: dict[str, list] = defaultdict(list)
    for call in calls:
        kinds[call.tags.get("mlflow.traceName", "other")].append(call)
    metrics = []
    for name, found in sorted(kinds.items()):
        seconds = [(call.execution_duration or 0) / 1000 for call in found]
        metrics.append(
            LlmMetrics(
                call=name,
                calls=len(found),
                failed=sum(1 for call in found if str(call.state).endswith("ERROR")),
                median_seconds=median(seconds),
                longest_seconds=max(seconds),
            )
        )
    return metrics


def read_metrics(session: Session) -> Metrics:
    return Metrics(
        documents=document_metrics(session), steps=step_metrics(session), llm=llm_metrics()
    )
