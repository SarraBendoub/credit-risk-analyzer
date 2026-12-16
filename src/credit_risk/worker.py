"""The background worker: takes queued jobs and runs the pipeline steps."""

import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk.db.models import Document, Job, StepRun
from credit_risk.pipeline.steps import STEPS


def claim_next_job(session: Session) -> Job | None:
    """Take the oldest queued job so that no other worker can take it."""
    job = session.scalar(
        select(Job)
        .where(Job.status == "queued")
        .order_by(Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.started_at = func.now()
    session.commit()
    return job


def run_job(session: Session, job: Job) -> None:
    """Run the pipeline steps of a job, skipping the steps already done."""
    document = session.get(Document, job.document_id)
    document.status = "processing"
    session.commit()

    done = set(
        session.scalars(
            select(StepRun.step).where(StepRun.job_id == job.id, StepRun.status == "done")
        )
    )

    for name, step in STEPS:
        if name in done:
            continue
        start = time.perf_counter()
        try:
            step(session, document)
        except Exception as error:
            session.rollback()
            session.add(
                StepRun(
                    job_id=job.id,
                    step=name,
                    status="failed",
                    duration_seconds=time.perf_counter() - start,
                    error=str(error),
                )
            )
            job.status = "failed"
            job.error = f"{name}: {error}"
            job.finished_at = func.now()
            document.status = "failed"
            session.commit()
            return
        session.add(
            StepRun(
                job_id=job.id,
                step=name,
                status="done",
                duration_seconds=time.perf_counter() - start,
            )
        )
        session.commit()

    job.status = "done"
    job.finished_at = func.now()
    document.status = "awaiting_review"
    session.commit()
