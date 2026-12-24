"""The REST API: the single entry point of the application."""

from io import BytesIO
from pathlib import Path
from typing import Annotated

import pypdfium2 as pdfium
from fastapi import Depends, FastAPI, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk.api.schemas import (
    CellOut,
    CorrectionIn,
    DecisionIn,
    DocumentOut,
    DocumentSummary,
    FailedCheck,
    NewValueIn,
    PageContent,
    PageSummary,
    Progress,
    RatioInput,
    RatioOut,
    StatementPage,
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
    Ratio,
    StepRun,
)
from credit_risk.db.session import get_session
from credit_risk.pipeline.checks import ANALYST, NUMBER_IN_SOURCE, UNIT_PLAUSIBLE
from credit_risk.pipeline.ratios import needed_fields
from credit_risk.pipeline.statements import NOTES, OTHER
from credit_risk.pipeline.steps import STEPS, run_checks, save_ratios, statement_type_of
from credit_risk.statement_types import StatementType
from credit_risk.storage import compute_hash, save_file

app = FastAPI(title="Credit Risk Analyzer")

AWAITING_REVIEW = "awaiting_review"
DIGITAL, SCANNED, MIXED = "digital", "scanned", "mixed"
VALIDATED = "validated"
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
    """Values can change only while the analyst reviews them: before, the pipeline may
    still replace them; after validation, ratios are calculated from them."""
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


def cell_grid(table: dict, values: dict, unmatched: list[dict]) -> list[list[CellOut]]:
    """A table as rows of cells. Each cell is linked to the value read from it (same page,
    same position); the amounts of a row that gave no value carry the pipeline's reason."""
    grid = [
        [CellOut(text="", box=None) for _ in range(table["columns"])] for _ in range(table["rows"])
    ]
    for cell in table["cells"]:
        box = cell.get("position")
        value = values.get(tuple(box)) if box else None
        grid[cell["row"]][cell["column"]] = CellOut(
            text=cell["text"],
            box=box,
            value_id=value.id if value else None,
            value=value.value if value else None,
            check_status=value.check_status if value else None,
        )
    for row in grid:
        if not any(cell.value_id for cell in row):
            mark_not_read(row, unmatched)
    return grid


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
        grid[cell["row"]][cell["column"]] = CellOut(text=cell["text"], box=cell.get("position"))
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
    names = {
        statement.id: statement.name
        for statement in statement_type_of(session, document).statements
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
                cell_grid(table, values.get(page.number, {}), page.unmatched_rows or [])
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
    session.delete(document)
    session.commit()
    # Only the application's own copy is removed, never a file elsewhere on the disk.
    if stored.parent.resolve() == Path(settings.storage_dir).resolve():
        stored.unlink(missing_ok=True)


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


@app.patch("/values/{value_id}")
def correct_value(value_id: int, correction: CorrectionIn, session: SessionDependency) -> ValueOut:
    """Correct a value. The old value, the new one and the reason are kept, and the checks
    run again, so the analyst sees at once whether the statement now adds up."""
    value = session.get(ExtractedValue, value_id)
    if value is None:
        raise HTTPException(404, f"Value {value_id} not found.")
    document = get_document(session, value.document_id)
    require_review(document)
    session.add(
        Correction(
            extracted_value_id=value.id,
            old_value=value.value,
            new_value=correction.value,
            reason=correction.reason,
        )
    )
    value.value = correction.value
    value.source = ANALYST
    run_checks(session, document)
    session.commit()
    return values_out(session, document, [value])[0]


@app.post("/documents/{document_id}/values", status_code=201)
def add_value(document_id: int, new: NewValueIn, session: SessionDependency) -> ValueOut:
    """Add a value the pipeline did not find, read by the analyst on the given page."""
    document = get_document(session, document_id)
    require_review(document)
    if new.field not in statement_type_of(session, document).fields:
        raise HTTPException(422, f"Unknown field {new.field!r}.")
    page = session.scalar(
        select(Page).where(Page.document_id == document.id, Page.number == new.page_number)
    )
    if page is None:
        raise HTTPException(422, f"The document has no page {new.page_number}.")
    existing = session.scalar(
        select(ExtractedValue).where(
            ExtractedValue.document_id == document.id,
            ExtractedValue.field == new.field,
            ExtractedValue.period_end == new.period_end,
            ExtractedValue.column_type == new.column_type,
        )
    )
    if existing is not None:
        raise HTTPException(409, f"This value exists as value {existing.id}: correct it.")
    value = ExtractedValue(
        document_id=document.id,
        field=new.field,
        period_end=new.period_end,
        column_type=new.column_type,
        value=new.value,
        raw_text=str(new.value),
        page_number=new.page_number,
        source=ANALYST,
    )
    session.add(value)
    session.flush()
    session.add(
        Correction(
            extracted_value_id=value.id, old_value=None, new_value=new.value, reason=new.reason
        )
    )
    run_checks(session, document)
    session.commit()
    return values_out(session, document, [value])[0]


@app.post("/documents/{document_id}/validate")
def validate_document(document_id: int, session: SessionDependency) -> DocumentOut:
    """Validate the reviewed values and calculate the ratios from them: from now on they
    are used for ratios and the report. Failed checks do not block validation; missing
    required fields do."""
    document = get_document(session, document_id)
    require_review(document)
    if document.period_end is None:
        raise HTTPException(422, "The period end of the document is not known.")
    missing = missing_fields(session, document)
    if missing:
        raise HTTPException(422, f"Required fields are missing: {', '.join(missing)}.")
    document.status = VALIDATED
    save_ratios(session, document)
    session.commit()
    return document_out(session, document)


def ratios_out(session: Session, document: Document, saved: list[Ratio]) -> list[RatioOut]:
    """The ratios with what the statement type says of them and the validated figures they
    use, each with its source; in the order of the statement type, the latest period first."""
    statement_type = statement_type_of(session, document)
    described = {ratio.id: (order, ratio) for order, ratio in enumerate(statement_type.ratios)}
    figures: dict[tuple, ExtractedValue] = {
        (value.period_end, value.field): value
        for value in session.scalars(
            select(ExtractedValue).where(
                ExtractedValue.document_id == document.id, ExtractedValue.column_type == "real"
            )
        )
    }
    shown = sorted(
        (ratio for ratio in saved if ratio.name in described),
        key=lambda ratio: (-ratio.period_end.toordinal(), described[ratio.name][0]),
    )
    result = []
    for ratio in shown:
        about = described[ratio.name][1]
        fields = sorted(needed_fields(statement_type, about.formula))
        if (ratio.period_end, "net_income") not in figures and "net_income" in fields:
            fields += ["profit_after_tax", "extraordinary_items"]  # the fallback used
        inputs = [
            RatioInput(
                field=field,
                value=value.value,
                raw_text=value.raw_text,
                page_number=value.page_number,
                label=statement_type.fields[field].label
                if field in statement_type.fields
                else field,
            )
            for field in fields
            if (value := figures.get((ratio.period_end, field)))
        ]
        result.append(
            RatioOut(
                id=ratio.id,
                ratio=ratio.name,
                name=about.name,
                family=about.family,
                unit=about.unit,
                meaning=about.meaning,
                formula=about.formula,
                period_end=ratio.period_end,
                value=ratio.value,
                missing=ratio.missing,
                inputs=inputs,
                warnings=ratio.warnings,
                decision=ratio.decision,
                decision_reason=ratio.decision_reason,
                formula_version=ratio.formula_version,
            )
        )
    return result


@app.get("/documents/{document_id}/ratios")
def read_ratios(document_id: int, session: SessionDependency) -> list[RatioOut]:
    """The ratios of each period, with their figures and sources; none before validation."""
    document = get_document(session, document_id)
    saved = session.scalars(select(Ratio).where(Ratio.document_id == document.id)).all()
    return ratios_out(session, document, list(saved))


@app.post("/ratios/{ratio_id}/decision")
def decide_ratio(ratio_id: int, decision: DecisionIn, session: SessionDependency) -> RatioOut:
    """The analyst accepts a ratio for the report or refuses it, with a reason; a decision
    can be changed."""
    ratio = session.get(Ratio, ratio_id)
    if ratio is None:
        raise HTTPException(404, f"Ratio {ratio_id} not found.")
    document = get_document(session, ratio.document_id)
    if document.status != VALIDATED:
        raise HTTPException(409, f"The document is {document.status}, not validated.")
    reason = (decision.reason or "").strip() or None
    if decision.decision == "refused" and reason is None:
        raise HTTPException(422, "Give the reason the ratio is refused.")
    ratio.decision, ratio.decision_reason = decision.decision, reason
    session.commit()
    return ratios_out(session, document, [ratio])[0]
