"""The monitoring page: is the system still working well? For whoever runs it, apart from
the analyst's work on a document."""

from statistics import median

import pandas as pd
import streamlit as st

from credit_risk.ui import design
from credit_risk.ui.texts import text, word


def percent(part: int, whole: int, language: str) -> str:
    """A share as read on the page; a dash when there is nothing to divide by."""
    if not whole:
        return "–"
    shown = f"{100 * part / whole:.1f} %"
    return shown.replace(".", ",") if language == "fr" else shown


def duration(seconds: float | None, language: str) -> str:
    """ "48 s", "6 min 12 s"; tenths under ten seconds, and never "0.0 s"."""
    if seconds is None:
        return "–"
    if seconds < 0.1:
        return "< 0,1 s" if language == "fr" else "< 0.1 s"
    if seconds < 10:
        shown = f"{seconds:.1f} s"
        return shown.replace(".", ",") if language == "fr" else shown
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest:02d} s" if minutes else f"{rest} s"


def indicators(metrics: dict, language: str) -> list[tuple[str, str, str]]:
    """The figures at the top of the page: name, value, and what it is counted on."""
    documents = metrics["documents"]
    failed = sum(1 for document in documents if document["status"] == "failed")
    per_page = [d["seconds"] / d["pages"] for d in documents if d["seconds"] and d["pages"]]
    checks = sum(document["checks"] for document in documents)
    checks_failed = sum(document["checks_failed"] for document in documents)
    accepted = sum(document["accepted"] for document in documents)
    corrected = sum(document["corrected"] for document in documents)
    without_llm = sum(1 for document in documents if document["llm_problems"])

    def said(name: str, value: str, **counted) -> tuple[str, str, str]:
        detail = text(language, f"monitoring.{name}.detail", **counted)
        return text(language, f"monitoring.{name}"), value, detail

    return [
        said("failures", percent(failed, len(documents), language), part=failed,
             whole=len(documents)),
        said("per_page", duration(median(per_page) if per_page else None, language),
             whole=len(per_page)),
        said("checks", percent(checks_failed, checks, language), part=checks_failed, whole=checks),
        said("corrections", percent(corrected, accepted, language), part=corrected,
             whole=accepted),
        said("without_llm", str(without_llm), whole=len(documents)),
    ]  # fmt: skip


def steps_table(steps: list[dict], language: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                text(language, "monitoring.step"): word(language, "step", step["step"]),
                text(language, "monitoring.median"): duration(step["median_seconds"], language),
                text(language, "monitoring.longest"): duration(step["longest_seconds"], language),
                text(language, "monitoring.runs"): step["runs"],
                text(language, "monitoring.failed"): step["failed"],
            }
            for step in steps
        ]
    )


def calls_table(calls: list[dict], language: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                text(language, "monitoring.call"): word(language, "llm_call", call["call"]),
                text(language, "monitoring.median"): duration(call["median_seconds"], language),
                text(language, "monitoring.longest"): duration(call["longest_seconds"], language),
                text(language, "monitoring.runs"): call["calls"],
                text(language, "monitoring.failed"): call["failed"],
            }
            for call in calls
        ]
    )


def documents_table(documents: list[dict], language: str) -> pd.DataFrame:
    """The documents, the latest processed first: what changes over time is read downwards."""
    rows = []
    for document in documents:
        problems = [word(language, "warning", problem) for problem in document["llm_problems"]]
        if document["error"]:
            problems.insert(0, document["error"])
        per_page = document["seconds"] / document["pages"] if (
            document["seconds"] and document["pages"]
        ) else None  # fmt: skip
        processed = document["processed_at"]
        rows.append(
            {
                text(language, "monitoring.processed"): processed[:16].replace("T", " ")
                if processed
                else word(language, "status", document["status"]),
                text(language, "document"): f"#{document['id']} "
                + (document["company"] or text(language, "company_not_found")),
                text(language, "monitoring.pages"): document["pages"],
                text(language, "monitoring.scanned"): document["scanned_pages"],
                text(language, "monitoring.time"): duration(document["seconds"], language),
                text(language, "monitoring.time_per_page"): duration(per_page, language),
                text(language, "monitoring.checks_failed"): (
                    f"{document['checks_failed']} / {document['checks']}"
                ),
                text(language, "monitoring.corrected"): (
                    f"{document['corrected']} / {document['accepted']}"
                ),
                text(language, "monitoring.problem"): " · ".join(problems),
            }
        )
    return pd.DataFrame(rows)


def show(metrics: dict, language: str) -> None:
    st.html(design.indicators_html(indicators(metrics, language)))
    if not metrics["documents"]:
        st.info(text(language, "no_document"))
        return
    steps_side, calls_side = st.columns([3, 2], gap="large")
    with steps_side:
        st.subheader(text(language, "monitoring.steps"))
        st.dataframe(steps_table(metrics["steps"], language), hide_index=True, width="stretch")
    with calls_side:
        st.subheader(text(language, "monitoring.llm"))
        if metrics["llm"] is None:
            st.info(text(language, "monitoring.no_mlflow"))
        elif not metrics["llm"]:
            st.info(text(language, "monitoring.no_call"))
        else:
            st.dataframe(calls_table(metrics["llm"], language), hide_index=True, width="stretch")
    st.subheader(text(language, "monitoring.documents"))
    st.caption(text(language, "monitoring.documents_explained"))
    documents = documents_table(metrics["documents"], language)
    st.dataframe(documents, hide_index=True, width="stretch", height=35 * (len(documents) + 1) + 3)
