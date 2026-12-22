"""The REST API: the single entry point of the application."""

from io import BytesIO
from typing import Annotated

import pypdfium2 as pdfium
from fastapi import Depends, FastAPI, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from credit_risk.api.schemas import (
    CorrectionIn,
    DocumentOut,
    DocumentSummary,
    FailedCheck,
    NewValueIn,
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
)
from credit_risk.db.session import get_session
from credit_risk.pipeline.checks import ANALYST, NUMBER_IN_SOURCE, UNIT_PLAUSIBLE
from credit_risk.pipeline.steps import run_checks, statement_type_of
from credit_risk.statement_types import StatementType
from credit_risk.storage import compute_hash, save_file

app = FastAPI(title="Credit Risk Analyzer")

AWAITING_REVIEW = "awaiting_review"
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


def document_out(session: Session, document: Document) -> DocumentOut:
    company = session.get(Company, document.company_id) if document.company_id else None
    return DocumentOut(
        id=document.id,
        status=document.status,
        company=company.name if company else None,
        period_end=document.period_end,
        page_count=session.scalar(select(func.count()).where(Page.document_id == document.id)),
        fiscal_year=document.fiscal_year,
        unit=document.unit,
        warnings=document.warnings or [],
        uploaded_at=document.uploaded_at,
        missing_fields=missing_fields(session, document),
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
        select(Document, Company.name)
        .outerjoin(Company, Company.id == Document.company_id)
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
    ).all()
    return [
        DocumentSummary(
            id=document.id,
            status=document.status,
            company=company,
            period_end=document.period_end,
            uploaded_at=document.uploaded_at,
        )
        for document, company in rows
    ]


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
    """Validate the reviewed values: from now on they can be used for ratios and the report.
    Failed checks do not block validation (the analyst has reviewed them); missing required
    fields do."""
    document = get_document(session, document_id)
    require_review(document)
    if document.period_end is None:
        raise HTTPException(422, "The period end of the document is not known.")
    missing = missing_fields(session, document)
    if missing:
        raise HTTPException(422, f"Required fields are missing: {', '.join(missing)}.")
    document.status = VALIDATED
    session.commit()
    return document_out(session, document)
