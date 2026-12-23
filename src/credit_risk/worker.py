"""The background worker: takes queued jobs and runs the pipeline steps."""

import logging
import time
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from credit_risk.db.models import Document, Job, StepRun
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.steps import STEPS
from credit_risk.tracing import start_tracing

POLL_SECONDS = 2
STUCK_AFTER = timedelta(minutes=30)
MAX_ATTEMPTS = 3

logger = logging.getLogger(__name__)


def requeue_stuck_jobs(session: Session, stuck_after: timedelta = STUCK_AFTER) -> int:
    """Put back in the queue the jobs left running by a worker that stopped.

    A job that already used all its attempts is marked failed instead, so that a
    document that always crashes the worker does not loop forever.
    """
    stuck = session.scalars(
        select(Job)
        .where(Job.status == "running", Job.started_at < func.now() - stuck_after)
        .with_for_update(skip_locked=True)
    ).all()
    for job in stuck:
        document = session.get(Document, job.document_id)
        if job.attempts >= MAX_ATTEMPTS:
            job.status = "failed"
            job.error = f"Stopped after {job.attempts} attempts"
            job.finished_at = func.now()
            document.status = "failed"
        else:
            job.status = "queued"
            document.status = "queued"
    session.commit()
    return len(stuck)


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
    """Run the pipeline steps of a job, skipping the steps already done.

    Each step gets a step_run row as soon as it starts (status "running"), so the
    step in progress can be watched; the row is completed when the step ends.
    """
    document = session.get(Document, job.document_id)
    document.status = "processing"
    # Steps left "running" by a worker that stopped will never end: say so.
    session.execute(
        update(StepRun)
        .where(StepRun.job_id == job.id, StepRun.status == "running")
        .values(status="interrupted")
    )
    session.commit()

    done = set(
        session.scalars(
            select(StepRun.step).where(StepRun.job_id == job.id, StepRun.status == "done")
        )
    )

    for name, step in STEPS:
        if name in done:
            continue
        run = StepRun(job_id=job.id, step=name, status="running")
        session.add(run)
        session.commit()
        logger.info("Job %s: step %s started", job.id, name)
        start = time.perf_counter()
        try:
            step(session, document)
            session.flush()  # a row the database refuses fails this step, not the worker
        except Exception as error:
            session.rollback()
            run.status = "failed"
            run.duration_seconds = time.perf_counter() - start
            run.error = str(error)
            job.status = "failed"
            job.error = f"{name}: {error}"
            job.finished_at = func.now()
            document.status = "failed"
            session.commit()
            logger.error("Job %s: step %s failed: %s", job.id, name, error)
            return
        run.status = "done"
        run.duration_seconds = time.perf_counter() - start
        session.commit()
        logger.info("Job %s: step %s done in %.1f s", job.id, name, run.duration_seconds)

    job.status = "done"
    job.finished_at = func.now()
    document.status = "awaiting_review"
    session.commit()


def main() -> None:
    """Take and run jobs forever. Stop with Ctrl+C."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    start_tracing()
    logger.info("Worker started, waiting for jobs")
    while True:
        try:
            with SessionLocal() as session:
                requeued = requeue_stuck_jobs(session)
                if requeued:
                    logger.warning("%s stuck job(s) put back in the queue or failed", requeued)
                job = claim_next_job(session)
                if job is None:
                    time.sleep(POLL_SECONDS)
                    continue
                logger.info("Job %s started (document %s)", job.id, job.document_id)
                run_job(session, job)
                logger.info("Job %s finished with status %s", job.id, job.status)
        except Exception:
            logger.exception("Unexpected error, retrying in a moment")
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
