"""The REST API: the single entry point of the application."""

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import asdict
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from queue import Queue
from threading import Thread
from typing import Annotated, Literal

import httpx
import ollama
import pypdfium2 as pdfium
from fastapi import Depends, FastAPI, HTTPException, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk.agent.graph import Answer, DocumentAgent
from credit_risk.agent.local import local_agent
from credit_risk.agent.tools import notes_indexed
from credit_risk.api.schemas import (
    AnswerIn,
    AnswerOut,
    CellChoiceIn,
    CellOut,
    CompanyDocument,
    CompanyOut,
    DocumentOut,
    DocumentSummary,
    FailedCheck,
    PageContent,
    PageSummary,
    PlaceOut,
    Progress,
    QuestionIn,
    RatioInput,
    RatioOut,
    RatioTerm,
    ReportIn,
    ReportOut,
    StatementPage,
    SummaryOut,
    TableEditIn,
    Trend,
    TrendPoint,
    ValueOut,
)
from credit_risk.config import settings
from credit_risk.db.models import (
    CheckResult,
    Company,
    Correction,
    Document,
    ExtractedValue,
    Job,
    Page,
    Report,
    StepRun,
)
from credit_risk.db.session import SessionLocal, get_session
from credit_risk.figures import ratio_fields, real_figures
from credit_risk.monitoring import Metrics, read_metrics
from credit_risk.pipeline.checks import ANALYST, NUMBER_IN_SOURCE, UNIT_PLAUSIBLE
from credit_risk.pipeline.edits import EditError, edit_table
from credit_risk.pipeline.metadata import REAL
from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.pipeline.places import displayed_characters, place_of
from credit_risk.pipeline.ratios import calculate_ratios, formula_terms, formula_values
from credit_risk.pipeline.statements import NOTES, OTHER
from credit_risk.pipeline.steps import STEPS, run_checks, statement_type_of
from credit_risk.report.content import FigureIn, OutOfScope, build_report
from credit_risk.report.content import Report as ReportContent
from credit_risk.report.pdf import render_pdf
from credit_risk.report.summary import SummaryWriter
from credit_risk.statement_types import StatementType, normalize_label
from credit_risk.storage import compute_hash, save_file, stored_path
from credit_risk.tracing import start_tracing
from credit_risk.trends import YearRatio, best_by_year, outside_trends, year_ends

logger = logging.getLogger(__name__)
app = FastAPI(title="Credit Risk Analyzer")

AWAITING_REVIEW = "awaiting_review"
DIGITAL, SCANNED, MIXED = "digital", "scanned", "mixed"
CHECK_DESCRIPTIONS = {
    NUMBER_IN_SOURCE: "The number is not found in the text of its page",
    UNIT_PLAUSIBLE: "Total assets in dinars is outside the plausible range: check the unit",
}

SessionDependency = Annotated[Session, Depends(get_session)]


@app.post("/documents", status_code=201)
def upload_document(file: UploadFile, session: SessionDependency) -> dict:
    """Save a PDF and queue it for processing."""
    content = file.file.read()
    if not content.startswith(b"%PDF"):
        raise HTTPException(422, "The file is not a PDF.")

    file_hash = compute_hash(content)
    existing = session.scalar(select(Document).where(Document.file_hash == file_hash))
    if existing is not None:
        # The id lets the interface open the document already there.
        raise HTTPException(
            409,
            {
                "message": f"This file was already uploaded as document {existing.id}.",
                "document_id": existing.id,
            },
        )

    path = save_file(content, file_hash, settings.storage_dir)
    document = Document(file_path=path.as_posix(), file_hash=file_hash)
    session.add(document)
    session.flush()
    session.add(Job(document_id=document.id))
    session.commit()
    return {"document_id": document.id, "status": document.status}


def get_document(session: Session, document_id: int) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(404, f"Document {document_id} not found.")
    return document


def require_review(document: Document) -> None:
    """Figures change only once the pipeline is done with the document: before, it may
    still replace them."""
    if document.status != AWAITING_REVIEW:
        raise HTTPException(409, f"The document is {document.status}, not awaiting review.")


def missing_fields(session: Session, document: Document) -> list[str]:
    """Required fields with no real value for the document's period."""
    required = statement_type_of(session, document).required_fields
    found = set(
        session.scalars(
            select(ExtractedValue.field).where(
                ExtractedValue.document_id == document.id,
                ExtractedValue.period_end == document.period_end,
                ExtractedValue.column_type == "real",
            )
        )
    )
    return [field for field in required if field not in found]


def document_kind(pages: int, scanned: int) -> str | None:
    """Digital or scanned: scanned amounts are read by OCR and need a closer look."""
    if pages == 0:
        return None
    if scanned == 0:
        return DIGITAL
    return SCANNED if scanned == pages else MIXED


STEP_NAMES = [name for name, _ in STEPS]


def progress_of(session: Session, document: Document) -> Progress | None:
    """The latest job of the document: its place in the queue, or its running step."""
    job = session.scalar(
        select(Job).where(Job.document_id == document.id).order_by(Job.id.desc()).limit(1)
    )
    if job is None:
        return None
    waiting_before = 0
    if job.status == "queued":
        waiting_before = session.scalar(
            select(func.count()).where(
                (Job.status == "running") | ((Job.status == "queued") & (Job.id < job.id))
            )
        )
    step = session.scalar(
        select(StepRun.step)
        .where(StepRun.job_id == job.id, StepRun.status == "running")
        .order_by(StepRun.id.desc())
        .limit(1)
    )
    return Progress(
        job_status=job.status,
        waiting_before=waiting_before,
        step=step,
        step_number=STEP_NAMES.index(step) + 1 if step in STEP_NAMES else 0,
        step_count=len(STEP_NAMES),
    )


def document_out(session: Session, document: Document) -> DocumentOut:
    company = session.get(Company, document.company_id) if document.company_id else None
    pages, scanned = session.execute(
        select(func.count(), func.count().filter(Page.is_scanned.is_(True))).where(
            Page.document_id == document.id
        )
    ).one()
    return DocumentOut(
        id=document.id,
        status=document.status,
        company=company.name if company else None,
        company_id=document.company_id,
        period_end=document.period_end,
        page_count=pages,
        kind=document_kind(pages, scanned),
        fiscal_year=document.fiscal_year,
        unit=document.unit,
        warnings=document.warnings or [],
        uploaded_at=document.uploaded_at,
        missing_fields=missing_fields(session, document),
        progress=progress_of(session, document),
    )


def value_out(
    value: ExtractedValue, statement_type: StatementType, results: list[CheckResult]
) -> ValueOut:
    """A value with the checks on it that failed: the reasons it is flagged."""
    descriptions = {check.id: check.description for check in statement_type.checks}
    field = statement_type.fields.get(value.field)
    failed = [
        FailedCheck(
            check=result.check,
            description=descriptions.get(result.check) or CHECK_DESCRIPTIONS[result.check],
            detail=result.detail,
        )
        for result in results
        if not result.passed
        and value.field in result.fields
        and (result.period_end, result.column_type) == (value.period_end, value.column_type)
    ]
    return ValueOut(
        id=value.id,
        field=value.field,
        label=field.label if field else value.field,
        period_end=value.period_end,
        column_type=value.column_type,
        value=value.value,
        raw_text=value.raw_text,
        page_number=value.page_number,
        box=(value.position or {}).get("box"),
        source=value.source,
        check_status=value.check_status,
        failed_checks=failed,
        accepted=value.accepted,
    )


def values_out(session: Session, document: Document, values: list[ExtractedValue]) -> list:
    statement_type = statement_type_of(session, document)
    results = list(
        session.scalars(select(CheckResult).where(CheckResult.document_id == document.id))
    )
    return [value_out(value, statement_type, results) for value in values]


@app.get("/documents")
def list_documents(session: SessionDependency) -> list[DocumentSummary]:
    """All documents, the most recent first."""
    rows = session.execute(
        select(
            Document,
            Company.name,
            func.count(Page.id),
            func.count(Page.id).filter(Page.is_scanned.is_(True)),
        )
        .outerjoin(Company, Company.id == Document.company_id)
        .outerjoin(Page, Page.document_id == Document.id)
        .group_by(Document.id, Company.name)
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
    ).all()
    return [
        DocumentSummary(
            id=document.id,
            status=document.status,
            company=company,
            period_end=document.period_end,
            uploaded_at=document.uploaded_at,
            kind=document_kind(pages, scanned),
        )
        for document, company, pages, scanned in rows
    ]


@app.get("/documents/{document_id}/file")
def document_file(document_id: int, session: SessionDependency) -> Response:
    """The PDF as uploaded, for the analyst to read the whole document."""
    document = get_document(session, document_id)
    stored = Path(document.file_path)
    if not stored.is_file():
        raise HTTPException(404, "The PDF of this document is no longer stored.")
    return Response(stored.read_bytes(), media_type="application/pdf")


@app.get("/documents/{document_id}/pages/{number}/image")
def page_image(
    document_id: int,
    number: int,
    session: SessionDependency,
    scale: Annotated[float, Query(gt=0, le=4)] = 2,
) -> Response:
    """A page of the PDF as a PNG image, for the analyst to compare with the values. One
    PDF point is `scale` pixels, so positions saved in points are multiplied by it."""
    document = get_document(session, document_id)
    pdf = pdfium.PdfDocument(document.file_path)
    try:
        if not 1 <= number <= len(pdf):
            raise HTTPException(404, f"The document has no page {number}.")
        image = pdf[number - 1].render(scale=scale).to_pil()
    finally:
        pdf.close()
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return Response(buffer.getvalue(), media_type="image/png")


@app.post("/documents/{document_id}/pages/{number}/place")
def find_amounts(
    document_id: int, number: int, answer: AnswerIn, session: SessionDependency
) -> PlaceOut | None:
    """Where the amounts of an answer are printed on a notes page, for the analyst to check
    their row and column; nothing when they are not on it. The amounts of the statement
    pages are found in their tables (read_statements)."""
    document = get_document(session, document_id)
    page = session.scalar(
        select(Page).where(Page.document_id == document.id, Page.number == number)
    )
    if page is None:
        raise HTTPException(404, f"The document has no page {number}.")
    if page.statement_type != NOTES:
        return None
    if page.is_scanned:
        with pdfium.PdfDocument(document.file_path) as pdf:
            size = pdf[number - 1].get_size()
        place = place_of(answer.text, page.raw_tables or [], [], size)
    else:
        characters = displayed_characters(document.file_path, number)
        place = place_of(answer.text, page.raw_tables or [], characters)
    return PlaceOut(**asdict(place)) if place else None


def cell_grid(
    table: dict, values: dict, unmatched: list[dict], fields: dict[str, str] | None = None
) -> list[list[CellOut]]:
    """A table as rows of cells. Each cell is linked to the value read from it (same page,
    same position); the amounts of a row that gave no value carry the pipeline's reason.
    `fields` gives the name of each field, for the rows printed without a label."""
    grid = [
        [CellOut(text="", box=None) for _ in range(table["columns"])] for _ in range(table["rows"])
    ]
    for cell in table["cells"]:
        box = cell.get("position")
        value = values.get(tuple(box)) if box else None
        grid[cell["row"]][cell["column"]] = CellOut(
            text=cell["text"],
            box=box,
            printed=cell.get("printed"),
            value_id=value.id if value else None,
            value=value.value if value else None,
            check_status=value.check_status if value else None,
        )
    for row in grid:
        if not any(cell.value_id for cell in row):
            mark_not_read(row, unmatched)
    # An amount without a value is still an amount in the columns that gave values, unlike a
    # note number: "(13)" is not -13.
    for column in range(table["columns"]):
        if any(row[column].value_id for row in grid):
            for row in grid:
                row[column].amount = printed_amount(row[column].text)
    for index, row in enumerate(grid):
        found = [values[tuple(cell.box)] for cell in row if cell.value_id]
        if fields and found and not any(re.search(r"[^\W\d_]{3}", cell.text) for cell in row):
            row[0].added_label = name_of_row(grid, index, fields.get(found[0].field))
    return grid


def name_of_row(grid: list[list[CellOut]], index: int, name: str | None) -> str | None:
    """The name of a row printed without a label: "Immobilisations corporelles (net)" below
    the gross amount and its deductions, "(total)" below parts that add up to more."""
    if name is None:
        return None
    for row in reversed(grid[:index]):
        if normalize_label(row[0].text) == normalize_label(name):
            pairs = [
                (above.amount, cell.amount)
                for above, cell in zip(row, grid[index], strict=True)
                if above.amount is not None and cell.amount is not None
            ]
            if pairs:
                larger = all(abs(amount) > abs(above) for above, amount in pairs)
                return f"{name} ({'total' if larger else 'net'})"
    return name


def printed_amount(text: str) -> Decimal | None:
    """The amount a cell holds; None for a label, a year of the header or a lone dash."""
    if not re.search(r"\d", text) or re.fullmatch(r"(?:19|20)\d\d", text.strip()):
        return None
    try:
        return parse_amount(text)
    except AmountError:
        return None


def mark_not_read(row: list[CellOut], unmatched: list[dict]) -> None:
    """Find the unmatched rows saved by the pipeline for this table row (same label and
    amounts) and give their reason to the amount cells. A duplicate is saved once per
    amount, so several saved rows can match one table row."""
    texts = " ".join(cell.text for cell in row)
    for saved in unmatched:
        amounts = [amount for amount in saved["amounts"] if amount]
        # An amount is saved with the sign printed in its own column: "- 3 063".
        printed = {amount.lstrip("-+ ") for amount in amounts} | set(amounts)
        cells = [cell for cell in row if cell.text.strip() in printed]
        if amounts and saved["label"] in texts and len(cells) >= len(amounts):
            for cell in cells:
                cell.not_read = cell.not_read or saved["reason"]


PAGE_NAMES = {NOTES: "Notes", OTHER: "Other page"}


def page_name(page: Page, names: dict[str, str]) -> str:
    if page.statement_type is None:
        return "Not classified"
    return names.get(page.statement_type) or PAGE_NAMES.get(
        page.statement_type, page.statement_type
    )


def statement_names(session: Session, document: Document) -> dict[str, str]:
    return {s.id: s.name for s in statement_type_of(session, document).statements}


def raw_grid(table: dict) -> list[list[CellOut]]:
    """A table as Docling read it: its cells only, linked to nothing."""
    grid = [
        [CellOut(text="", box=None) for _ in range(table["columns"])] for _ in range(table["rows"])
    ]
    for cell in table["cells"]:
        grid[cell["row"]][cell["column"]] = CellOut(
            text=cell.get("printed", cell["text"]), box=cell.get("position")
        )
    return grid


@app.get("/documents/{document_id}/pages")
def list_pages(document_id: int, session: SessionDependency) -> list[PageSummary]:
    """Every page of the document, with what it holds and how many tables were read."""
    document = get_document(session, document_id)
    names = statement_names(session, document)
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id).order_by(Page.number)
    ).all()
    return [
        PageSummary(
            number=page.number,
            is_scanned=page.is_scanned,
            kind=page.statement_type,
            name=page_name(page, names),
            table_count=len(page.raw_tables or []),
            columns=page.columns or [],
        )
        for page in pages
    ]


@app.get("/documents/{document_id}/pages/{number}")
def read_page(document_id: int, number: int, session: SessionDependency) -> PageContent:
    """A page as Docling read it: text and tables, before the pipeline used them."""
    document = get_document(session, document_id)
    page = session.scalar(
        select(Page).where(Page.document_id == document.id, Page.number == number)
    )
    if page is None:
        raise HTTPException(404, f"The document has no page {number}.")
    return PageContent(
        number=page.number,
        is_scanned=page.is_scanned,
        kind=page.statement_type,
        name=page_name(page, statement_names(session, document)),
        table_count=len(page.raw_tables or []),
        columns=page.columns or [],
        text=page.text or "",
        tables=[raw_grid(table) for table in page.raw_tables or []],
    )


@app.get("/documents/{document_id}/statements")
def read_statements(document_id: int, session: SessionDependency) -> list[StatementPage]:
    """The statement pages of a document with their tables as extracted, for the analyst
    to compare with the PDF page by page."""
    document = get_document(session, document_id)
    statements = statement_type_of(session, document).statements
    names = {statement.id: statement.name for statement in statements}
    fields = {
        item.id: item.label
        for statement in statements
        for section in statement.sections
        for item in section.fields
    }
    pages = session.scalars(
        select(Page)
        .where(Page.document_id == document.id, Page.statement_type.not_in([OTHER, NOTES]))
        .order_by(Page.number)
    ).all()
    values: dict[int, dict] = {}
    for value in session.scalars(
        select(ExtractedValue).where(ExtractedValue.document_id == document.id)
    ):
        if value.position and value.position.get("box"):
            values.setdefault(value.page_number, {})[tuple(value.position["box"])] = value
    return [
        StatementPage(
            number=page.number,
            statement=page.statement_type,
            name=names.get(page.statement_type, page.statement_type),
            tables=[
                cell_grid(table, values.get(page.number, {}), page.unmatched_rows or [], fields)
                for table in page.raw_tables or []
            ],
        )
        for page in pages
    ]


@app.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, session: SessionDependency) -> None:
    """Delete a document with everything read from it: pages, values, checks, corrections
    and jobs, and its stored copy of the PDF. Refused while the worker processes it."""
    document = get_document(session, document_id)
    running = session.scalar(
        select(Job.id).where(Job.document_id == document.id, Job.status == "running")
    )
    if running is not None:
        raise HTTPException(409, "The document is being processed: delete it once it is done.")
    stored = Path(document.file_path)
    reports = [stored_path(path) for path in session.scalars(
        select(Report.file_path).where(Report.document_id == document.id)
    )]  # fmt: skip
    session.delete(document)
    session.commit()
    # Only the application's own copy is removed, never a file elsewhere on the disk.
    if stored.parent.resolve() == Path(settings.storage_dir).resolve():
        stored.unlink(missing_ok=True)
    for path in reports:
        if path.parent.resolve() == reports_dir().resolve():
            path.unlink(missing_ok=True)


@app.get("/documents/{document_id}")
def read_document(document_id: int, session: SessionDependency) -> DocumentOut:
    """The status, metadata and warnings of a document."""
    return document_out(session, get_document(session, document_id))


@app.get("/documents/{document_id}/values")
def read_values(document_id: int, session: SessionDependency) -> list[ValueOut]:
    """The values of a document, in page order, with their check status and the reasons
    they are flagged."""
    document = get_document(session, document_id)
    values = session.scalars(
        select(ExtractedValue)
        .where(ExtractedValue.document_id == document.id)
        .order_by(ExtractedValue.page_number, ExtractedValue.id)
    ).all()
    return values_out(session, document, list(values))


def review_value(session: Session, value_id: int) -> tuple[ExtractedValue, Document]:
    value = session.get(ExtractedValue, value_id)
    if value is None:
        raise HTTPException(404, f"Value {value_id} not found.")
    document = get_document(session, value.document_id)
    require_review(document)
    return value, document


@app.post("/values/{value_id}/accept")
def accept_value(value_id: int, session: SessionDependency) -> ValueOut:
    """The analyst accepts the line the pipeline proposed for this figure."""
    value, document = review_value(session, value_id)
    value.accepted = True
    session.commit()
    return values_out(session, document, [value])[0]


@app.put("/documents/{document_id}/figures")
def choose_cell(document_id: int, choice: CellChoiceIn, session: SessionDependency) -> ValueOut:
    """The analyst chooses the table cell that gives a figure for a period. Its amount is
    read from the table by the number parser, never typed; the line it replaces is kept
    as a correction, and the checks run again."""
    document = get_document(session, document_id)
    require_review(document)
    if choice.field not in statement_type_of(session, document).fields:
        raise HTTPException(422, f"Unknown field {choice.field!r}.")
    page = session.scalar(
        select(Page).where(Page.document_id == document.id, Page.number == choice.page_number)
    )
    tables = (page.raw_tables or []) if page else []
    if choice.table >= len(tables):
        raise HTTPException(422, f"Page {choice.page_number} has no table {choice.table}.")
    cell = next(
        (
            cell
            for cell in tables[choice.table]["cells"]
            if (cell["row"], cell["column"]) == (choice.row, choice.column)
        ),
        None,
    )
    try:
        amount = parse_amount(cell["text"]) if cell else None
    except AmountError:
        amount = None
    if amount is None:
        raise HTTPException(422, "This cell holds no amount.")
    value = session.scalar(
        select(ExtractedValue).where(
            ExtractedValue.document_id == document.id,
            ExtractedValue.field == choice.field,
            ExtractedValue.period_end == choice.period_end,
            ExtractedValue.column_type == REAL,
        )
    )
    old = value.value if value else None
    if value is None:
        value = ExtractedValue(
            document_id=document.id,
            field=choice.field,
            period_end=choice.period_end,
            column_type=REAL,
        )
        session.add(value)
    value.value = amount
    value.raw_text = cell["text"]
    value.page_number = choice.page_number
    value.position = {"box": cell.get("position")} if cell.get("position") else None
    value.source = ANALYST
    value.accepted = True
    session.flush()
    session.add(
        Correction(
            extracted_value_id=value.id,
            old_value=old,
            new_value=amount,
            reason="line chosen by the analyst",
        )
    )
    run_checks(session, document)
    session.commit()
    return values_out(session, document, [value])[0]


def statement_page(session: Session, document_id: int, number: int) -> tuple[Document, Page]:
    """A statement page the analyst can work on."""
    document = get_document(session, document_id)
    require_review(document)
    page = session.scalar(
        select(Page).where(
            Page.document_id == document.id,
            Page.number == number,
            Page.statement_type.not_in([OTHER, NOTES]),
        )
    )
    if page is None:
        raise HTTPException(404, f"Page {number} is not a statement page.")
    return document, page


@app.put("/documents/{document_id}/pages/{number}/tables/{table}", status_code=204)
def correct_table(
    document_id: int, number: int, table: int, change: TableEditIn, session: SessionDependency
) -> None:
    """The analyst corrects cells of a statement table. The text read from the PDF is kept,
    the figures of the corrected rows are read again, and the checks run again; the
    corrected figures wait for the analyst to accept them."""
    document, page = statement_page(session, document_id, number)
    if not 0 <= table < len(page.raw_tables or []):
        raise HTTPException(422, f"Page {number} has no table {table}.")
    changes = {(cell.row, cell.column): cell.text for cell in change.cells}
    try:
        edit_table(session, document, page, table, changes)
    except EditError as error:
        raise HTTPException(422, str(error)) from None
    session.commit()


@app.post("/documents/{document_id}/pages/{number}/accept")
def accept_page(document_id: int, number: int, session: SessionDependency) -> dict:
    """The analyst compared the whole page with the PDF: every figure read on it is
    accepted. The amounts without a field stay as they are."""
    document, page = statement_page(session, document_id, number)
    values = session.scalars(
        select(ExtractedValue).where(
            ExtractedValue.document_id == document.id, ExtractedValue.page_number == page.number
        )
    ).all()
    for value in values:
        value.accepted = True
    session.commit()
    return {"accepted": len(values)}


def ratio_terms(statement_type: StatementType, formula: str, known: dict, found: dict) -> list:
    """What each name of a formula stands for in the statement tables, with its value."""
    lines = {}
    for statement in statement_type.statements:
        labels = [item.label for section in statement.sections for item in section.fields]
        for section in statement.sections:
            for item in section.fields:
                label = item.label
                if labels.count(label) > 1 and section.titles:  # one wording, two sections
                    label = f"{label} ({section.titles[0].lower()})"
                lines[item.id] = (label, statement.id)
    terms = []
    for name, derived in formula_terms(statement_type, formula):
        label, statement_id = lines.get(name, (None, None))
        value = known.get(name)
        terms.append(
            RatioTerm(
                name=name,
                formula=derived,
                label=label,
                statement=statement_id,
                value=None if value is None else round(Decimal(value), 3),
                found=name in found or (derived is not None and value is not None),
                page_number=found[name].page_number if name in found else None,
            )
        )
    return terms


@app.get("/documents/{document_id}/ratios")
def read_ratios(document_id: int, session: SessionDependency) -> list[RatioOut]:
    """The ratios of each real period, calculated now from the current figures, each
    figure with its source and whether the analyst accepted it; the latest period first,
    in the order of the statement type."""
    document = get_document(session, document_id)
    statement_type = statement_type_of(session, document)
    figures = real_figures(session, document)
    described = {ratio.id: ratio for ratio in statement_type.ratios}
    result = []
    for period_end in sorted(figures, reverse=True):
        found = figures[period_end]
        values = {field: value.value for field, value in found.items()}
        known = formula_values(statement_type, values, document.unit)
        for calculated in calculate_ratios(statement_type, values, document.unit):
            about = described[calculated.id]
            fields = ratio_fields(statement_type, about.formula, found)
            inputs = [
                RatioInput(
                    value_id=value.id,
                    field=field,
                    label=statement_type.fields[field].label,
                    value=value.value,
                    raw_text=value.raw_text,
                    page_number=value.page_number,
                    accepted=value.accepted,
                )
                for field in fields
                if (value := found.get(field))
            ]
            result.append(
                RatioOut(
                    ratio=calculated.id,
                    name=about.name,
                    family=about.family,
                    unit=about.unit,
                    meaning=about.meaning,
                    formula=about.formula,
                    terms=ratio_terms(statement_type, about.formula, known, found),
                    period_end=period_end,
                    value=None if calculated.value is None else round(Decimal(calculated.value), 6),
                    needs=fields,
                    missing=list(calculated.missing),
                    warnings=list(calculated.warnings),
                    inputs=inputs,
                    better=about.better,
                    accepted=bool(inputs) and all(figure.accepted for figure in inputs),
                    formula_version=calculated.formula_version,
                )
            )
    return result


@app.get("/companies/{company_id}")
def read_company(company_id: int, session: SessionDependency) -> CompanyOut:
    """The documents of a company and its ratios over the years. Every annual statement of
    the company counts; each value says which document it comes from and whether the analyst
    accepted its figures."""
    company = session.get(Company, company_id)
    if company is None:
        raise HTTPException(404, f"Company {company_id} not found.")
    rows = session.execute(
        select(Document, func.count(Page.id), func.count(Page.id).filter(Page.is_scanned))
        .outerjoin(Page, Page.document_id == Document.id)
        .where(Document.company_id == company.id)
        .group_by(Document.id)
        .order_by(Document.period_end.desc().nulls_last(), Document.id.desc())
    ).all()
    described: dict[str, RatioOut] = {}
    found = []
    for document, _, _ in rows:
        if (
            document.status != AWAITING_REVIEW
            or document.period_end is None
            or outside_trends(document.warnings or [])
        ):
            continue
        for ratio in read_ratios(document.id, session):
            described.setdefault(ratio.ratio, ratio)
            found.append(
                YearRatio(
                    ratio.ratio,
                    ratio.period_end,
                    ratio.value,
                    ratio.accepted,
                    document.id,
                    document.period_end,
                )
            )
    best = best_by_year(found)
    years = year_ends(period for _, period in best)
    trends = []
    for name, about in described.items():
        points = [
            TrendPoint(
                period_end=year,
                value=item.value,
                accepted=item.accepted,
                document_id=item.document_id,
            )
            if (item := best.get((name, year)))
            else TrendPoint(period_end=year, value=None)
            for year in years
        ]
        if any(point.value is not None for point in points):
            trends.append(
                Trend(
                    ratio=name,
                    name=about.name,
                    family=about.family,
                    unit=about.unit,
                    better=about.better,
                    points=points,
                )
            )
    return CompanyOut(
        id=company.id,
        name=company.name,
        documents=[
            CompanyDocument(
                id=document.id,
                status=document.status,
                period_end=document.period_end,
                kind=document_kind(pages, scanned),
                left_out=outside_trends(document.warnings or []),
            )
            for document, pages, scanned in rows
        ],
        trends=trends,
    )


@app.get("/metrics")
def metrics(session: SessionDependency) -> Metrics:
    """Is the system still working well: processing times, failures, checks, corrections."""
    return read_metrics(session)


# --- Questions -----------------------------------------------------------------------


LLM_ERRORS = (ConnectionError, httpx.HTTPError, ollama.ResponseError)
LLM_SILENT = "The local LLM does not answer: is Ollama running?"


def question_agent(session: Session, document_id: int) -> DocumentAgent:
    """The agent that answers questions; replaced in the tests."""
    start_tracing()  # each question is traced in MLflow
    return local_agent(session, document_id)


@app.post("/documents/{document_id}/questions")
def ask_question(document_id: int, asked: QuestionIn, session: SessionDependency) -> AnswerOut:
    """The agent's answer to one question on the document, checked by code. Each question
    stands alone: the agent does not see the ones before. Nothing is saved."""
    require_review(get_document(session, document_id))
    try:
        agent = question_agent(session, document_id)
        answer = agent.ask(asked.question, asked.language, asked.notes_only)
    except LLM_ERRORS as error:
        raise HTTPException(503, LLM_SILENT) from error
    return answer_out(session, document_id, answer)


@app.post("/documents/{document_id}/questions/followed")
def ask_and_follow(
    document_id: int, asked: QuestionIn, session: SessionDependency
) -> StreamingResponse:
    """The same answer, preceded by the steps of the agent: one JSON object per line,
    {"step": ...} while it works, then {"answer": ...} or {"error": ...}."""
    require_review(get_document(session, document_id))
    told: Queue[dict] = Queue()

    def work() -> None:
        # Its own session: the one of the request can be closed before the answer is ready.
        try:
            with SessionLocal() as own:
                answer = question_agent(own, document_id).ask(
                    asked.question,
                    asked.language,
                    asked.notes_only,
                    follow=lambda step: told.put({"step": step}),
                )
                told.put({"answer": answer_out(own, document_id, answer).model_dump()})
        except LLM_ERRORS:
            told.put({"error": LLM_SILENT})
        except Exception:  # the line must end with something, or the screen waits forever
            logger.exception("The question could not be answered")
            told.put({"error": "The question could not be answered: see the API's log."})

    def lines() -> Iterator[str]:
        Thread(target=work, daemon=True).start()
        while True:
            line = told.get()
            yield json.dumps(line) + "\n"
            if "step" not in line:
                return

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def answer_out(session: Session, document_id: int, answer: Answer) -> AnswerOut:
    return AnswerOut(
        text=answer.text,
        checked=answer.checked,
        not_verified=answer.not_verified,
        notes_searchable=notes_indexed(session, document_id),
        pages=answer.pages,
        seconds=round(answer.seconds, 2),
        model=settings.agent_model,
    )


# --- Report --------------------------------------------------------------------------


def reports_dir() -> Path:
    return Path(settings.storage_dir) / "reports"


def summary_writer() -> SummaryWriter:
    """The LLM that writes report summaries; replaced in the tests."""
    start_tracing()  # each summary is traced in MLflow when it runs
    return SummaryWriter(settings.summary_model, ollama.Client(settings.ollama_url))


def report_content(session: Session, document: Document) -> ReportContent:
    """The content of the report, from the accepted real figures of the document."""
    require_review(document)
    figures = {
        period_end: {
            field: FigureIn(
                value.value,
                value.raw_text,
                value.page_number,
                value.accepted,
                corrected="printed" in (value.position or {}),
            )
            for field, value in found.items()
        }
        for period_end, found in real_figures(session, document).items()
    }
    if not any(figure.accepted for found in figures.values() for figure in found.values()):
        raise HTTPException(422, "No figure is accepted yet: accept figures first.")
    company = session.get(Company, document.company_id) if document.company_id else None
    try:
        return build_report(
            statement_type_of(session, document),
            company.name if company else None,
            document.unit,
            document.warnings or [],
            figures,
            document.period_end,
        )
    except OutOfScope as error:
        raise HTTPException(
            422, f"Out of the scope of version 1 ({error}): no report is made."
        ) from error


@app.post("/documents/{document_id}/summary")
def write_summary(
    document_id: int, session: SessionDependency, language: Literal["en", "fr"] = "fr"
) -> SummaryOut:
    """A summary draft written by the local LLM, with the accepted values put in by code.
    It is not saved: the analyst reads it, edits it, then creates the report."""
    content = report_content(session, get_document(session, document_id))
    writer = summary_writer()
    try:
        draft = writer.write(content, language)
    except LLM_ERRORS as error:
        raise HTTPException(503, LLM_SILENT) from error
    return SummaryOut(
        text=draft.text,
        template=draft.template,
        problems=draft.problems,
        attempts=draft.attempts,
        seconds=round(draft.seconds, 2),
        model=writer.model,
    )


def report_out(report: Report) -> ReportOut:
    return ReportOut(
        id=report.id,
        document_id=report.document_id,
        language=report.language,
        summary_by=report.summary_by,
        created_at=report.created_at,
    )


@app.post("/documents/{document_id}/reports", status_code=201)
def create_report(document_id: int, choice: ReportIn, session: SessionDependency) -> ReportOut:
    """The PDF report, from the accepted figures and the summary the analyst kept; the
    file is saved and kept with the document."""
    document = get_document(session, document_id)
    content = report_content(session, document)
    summary = (choice.summary or "").strip() or None
    pdf = render_pdf(content, summary, choice.summary_by, choice.language)
    report = Report(
        document_id=document.id,
        language=choice.language,
        summary=summary,
        summary_by=choice.summary_by,
        model=choice.model if choice.summary_by == "llm" else None,
        file_path="",
    )
    session.add(report)
    session.flush()
    folder = reports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"document_{document.id}_report_{report.id}.pdf"
    path.write_bytes(pdf)
    report.file_path = path.as_posix()
    session.commit()
    return report_out(report)


@app.get("/documents/{document_id}/reports")
def list_reports(document_id: int, session: SessionDependency) -> list[ReportOut]:
    """The reports created for a document, the latest first."""
    document = get_document(session, document_id)
    reports = session.scalars(
        select(Report).where(Report.document_id == document.id).order_by(Report.id.desc())
    )
    return [report_out(report) for report in reports]


@app.get("/reports/{report_id}/file")
def report_file(report_id: int, session: SessionDependency) -> Response:
    report = session.get(Report, report_id)
    if report is None or not stored_path(report.file_path).is_file():
        raise HTTPException(404, f"Report {report_id} not found.")
    return Response(stored_path(report.file_path).read_bytes(), media_type="application/pdf")
