"""Watch the pipeline live: jobs in progress, the step running and the time spent.

Run with `python -m credit_risk.watch` and stop with Ctrl+C.
"""

import sys
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk.db.models import Job, Page, StepRun
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.steps import STEPS

REFRESH_SECONDS = 2
RECENT_JOBS = 3
ICONS = {
    "done": "✅",
    "running": "⏳",
    "failed": "❌",
    "interrupted": "⏹️",
    "waiting": "··",
    "not run": "—",
}


def format_duration(seconds: float | None) -> str:
    """A duration for people: "0.4 s", "12 s" or "1 min 12 s"."""
    if seconds is None:
        return ""
    if seconds < 10:
        return f"{seconds:.1f} s"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


def format_job(
    job_id: int, document_id: int, status: str, seconds: float | None, steps: dict
) -> list[str]:
    """The lines shown for one job. `steps` maps a step name to (status, seconds)."""
    lines = [f"Job {job_id} · document {document_id} · {status} · {format_duration(seconds)}"]
    # A step with no row yet is still to come in a running job; in a finished job, it
    # did not run (it failed earlier, or the step did not exist when the job ran).
    missing = "waiting" if status == "running" else "not run"
    for name, _ in STEPS:
        step_status, step_seconds = steps.get(name, (missing, None))
        icon = ICONS.get(step_status, "?")
        lines.append(f"  {icon} {name:<20} {step_status:<12} {format_duration(step_seconds)}")
    return lines


def format_extraction(pages: int, scanned: int, read: int, with_tables: int, tables: int) -> str:
    """One line on what was found in the document so far."""
    if not pages:
        return "  📄 pages not detected yet"
    return (
        f"  📄 {pages} pages ({scanned} scanned) · {read} read · "
        f"{tables} tables on {with_tables} pages"
    )


def extraction_summary(session: Session, document_id: int) -> str:
    """Count the pages, the pages read and the tables found for a document."""
    table_count = func.coalesce(func.jsonb_array_length(Page.raw_tables), 0)
    pages, scanned, read, with_tables, tables = session.execute(
        select(
            func.count(),
            func.count().filter(Page.is_scanned),
            func.count(Page.text),
            func.count().filter(table_count > 0),
            func.coalesce(func.sum(table_count), 0),
        ).where(Page.document_id == document_id)
    ).one()
    return format_extraction(pages, scanned, read, with_tables, tables)


def seconds_since(column):
    """SQL: the seconds between a time column and now, computed by the database."""
    return func.extract("epoch", func.now() - column)


def progress_lines(session: Session) -> list[str]:
    """Everything the watch screen shows, as lines of text."""
    queued = session.scalar(select(func.count()).where(Job.status == "queued"))
    running = session.execute(
        select(Job.id, Job.document_id, Job.status, seconds_since(Job.started_at))
        .where(Job.status == "running")
        .order_by(Job.id)
    ).all()
    recent = session.execute(
        select(
            Job.id,
            Job.document_id,
            Job.status,
            func.extract("epoch", Job.finished_at - Job.started_at),
        )
        .where(Job.status.in_(["done", "failed"]))
        .order_by(Job.finished_at.desc())
        .limit(RECENT_JOBS)
    ).all()

    lines = [f"Jobs waiting in the queue: {queued}", ""]
    if not running:
        lines += ["No job running.", ""]
    for job_id, document_id, status, seconds in [*running, *recent]:
        steps = {}
        for name, step_status, duration, elapsed in session.execute(
            select(
                StepRun.step,
                StepRun.status,
                StepRun.duration_seconds,
                seconds_since(StepRun.started_at),
            )
            .where(StepRun.job_id == job_id)
            .order_by(StepRun.id)
        ):
            seconds_spent = elapsed if step_status == "running" else duration
            steps[name] = (step_status, float(seconds_spent) if seconds_spent is not None else None)
        total = float(seconds) if seconds is not None else None
        job_lines = format_job(job_id, document_id, status, total, steps)
        lines += [*job_lines, extraction_summary(session, document_id), ""]
    return lines


def main() -> None:
    """Refresh the screen every few seconds until Ctrl+C."""
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        while True:
            with SessionLocal() as session:
                lines = progress_lines(session)
            # Clear the terminal, then print the new state at the top.
            print("\033[2J\033[H" + "\n".join(lines), flush=True)
            time.sleep(REFRESH_SECONDS)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
