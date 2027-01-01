"""The pipeline steps, run in order by the worker for each document."""

import logging
import re
import unicodedata
from collections.abc import Callable
from datetime import date
from pathlib import Path

import ollama
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from credit_risk.config import settings
from credit_risk.db.models import CheckResult, Company, Document, ExtractedValue, NoteChunk, Page
from credit_risk.pipeline import checks, digital, notes, scanned
from credit_risk.pipeline.checks import CheckedValue
from credit_risk.pipeline.llm_labels import CONFIRMED, LabelMapper, map_unknown_rows
from credit_risk.pipeline.metadata import Column, detect_metadata
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.statements import NOTES, OTHER, classify_pages
from credit_risk.pipeline.values import join_signs, map_statements
from credit_risk.statement_types import StatementType, get_statement_type

DEFAULT_STATEMENT_TYPE = "non_financial"
LLM_UNAVAILABLE = "llm_unavailable"  # document warning: unknown labels were not mapped
# Document warning: the notes are searched by their words only, not by their meaning.
NOTES_NOT_EMBEDDED = "notes_not_embedded"
LLM_ATTEMPTS = 2

log = logging.getLogger(__name__)


def statement_type_of(session: Session, document: Document) -> StatementType:
    """The statement type of the document's company; the default while it is not known."""
    company = session.get(Company, document.company_id) if document.company_id else None
    return get_statement_type(company.statement_type if company else DEFAULT_STATEMENT_TYPE)


def check_file(session: Session, document: Document) -> None:
    """Check that the stored file exists and starts like a PDF."""
    path = Path(document.file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    with path.open("rb") as file:
        if file.read(4) != b"%PDF":
            raise ValueError(f"Not a PDF file: {path}")


def detect_pages(session: Session, document: Document) -> None:
    """Save one page row per PDF page, saying whether the page is scanned."""
    # Remove the pages of an earlier attempt, so the step can safely run again.
    session.execute(delete(Page).where(Page.document_id == document.id))
    for number, is_scanned in enumerate(detect_page_types(document.file_path), start=1):
        session.add(Page(document_id=document.id, number=number, is_scanned=is_scanned))


def release_gpu_memory() -> None:
    """Give back the GPU memory PyTorch kept after reading the pages (its working memory at
    the peak, not the models). Without it the LLM of the next step does not fit on the GPU
    next to it, and Ollama runs it on the processor, many times slower."""
    import torch  # loaded by Docling already; imported here to keep this module light

    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def read_digital_pages(session: Session, document: Document) -> None:
    """Save the text of the digital pages, and the tables of their statement pages.
    Scanned pages are read by OCR later.

    The pages are classified from the PDF's text layer first, so that Docling reads the
    tables of the statement pages only; the other pages keep the text layer."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id, Page.is_scanned.is_(False))
    ).all()
    if not pages:
        return
    texts = digital.text_layer(document.file_path)
    statement_type = statement_type_of(session, document)
    statement_ids = {statement.id for statement in statement_type.statements}
    kinds = classify_pages(texts, statement_type)
    wanted = [page.number for page in pages if kinds[page.number - 1] in statement_ids]
    content = digital.read_pages(document.file_path, wanted)
    release_gpu_memory()
    for page in pages:
        page_content = content.get(page.number) or digital.PageContent(texts[page.number - 1])
        page.text = page_content.text
        page.raw_tables = page_content.tables


def read_scanned_pages(session: Session, document: Document) -> None:
    """Save the text and tables of the scanned pages, read with OCR."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id, Page.is_scanned.is_(True))
    ).all()
    if not pages:
        return
    content = scanned.read_scanned_pages(document.file_path, [page.number for page in pages])
    release_gpu_memory()
    for page in pages:
        page_content = content.get(page.number, digital.PageContent())
        page.text = page_content.text
        page.raw_tables = page_content.tables


def detect_statements(session: Session, document: Document) -> None:
    """Save what each page holds: a financial statement, the notes, or something else."""
    statement_type = statement_type_of(session, document)
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id).order_by(Page.number)
    ).all()
    kinds = classify_pages([page.text or "" for page in pages], statement_type)
    for page, kind in zip(pages, kinds, strict=True):
        page.statement_type = kind


def read_note_tables(session: Session, document: Document) -> None:
    """Save the wide tables of the digital notes pages, so that the agent knows the column of
    each amount. The notes keep their text: a failure here does not stop the document."""
    pages = session.scalars(
        select(Page).where(
            Page.document_id == document.id,
            Page.is_scanned.is_(False),
            Page.statement_type == NOTES,
        )
    ).all()
    wanted = [page.number for page in pages if digital.has_wide_table(page.text or "")]
    if not wanted:
        return
    try:
        tables = digital.read_note_tables(document.file_path, wanted)
    except Exception:
        log.exception("The tables of the notes could not be read: the agent uses their text")
        return
    finally:
        release_gpu_memory()
    for page in pages:
        if page.number in tables:
            page.raw_tables = tables[page.number]


def detect_document_metadata(session: Session, document: Document) -> None:
    """Save the company, period, unit and warnings of the document, and each page's columns."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id).order_by(Page.number)
    ).all()
    metadata = detect_metadata(
        [page.text or "" for page in pages], [page.statement_type or "" for page in pages]
    )
    document.period_end = metadata.period_end
    document.fiscal_year = metadata.period_end.year if metadata.period_end else None
    document.unit = metadata.unit
    document.warnings = metadata.warnings
    for page in pages:
        columns = metadata.columns.get(page.number)
        page.columns = [column.as_json() for column in columns] if columns else None
    if document.company_id is None and metadata.company:
        document.company_id = company_named(session, metadata.company).id


LEGAL_WORDS = {"societe", "ste", "sa", "suarl", "sarl", "anonyme"}


def company_key(name: str) -> str:
    """What tells a company from another in its name: "Société X - S.A." and "X" are one."""
    plain = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", plain.replace("s.a.", "sa").replace("s.a", "sa"))
    return "".join(word for word in words if word not in LEGAL_WORDS) or plain


def company_named(session: Session, name: str) -> Company:
    """The company with this name, created if it is not known yet. The same company is not
    always written the same way from one year to the next: letter case, accents, punctuation
    and legal form do not count."""
    key = company_key(name)
    known = session.scalars(select(Company).order_by(Company.id))
    company = next((company for company in known if company_key(company.name) == key), None)
    if company is None:
        company = Company(name=name)
        session.add(company)
        session.flush()  # to get its id
    return company


def label_mapper(statement_type: StatementType) -> LabelMapper:
    """The LLM that maps unknown labels (replaced by a fake one in tests)."""
    return LabelMapper(statement_type, settings.label_model, ollama.Client(settings.ollama_url))


def map_values(session: Session, document: Document) -> None:
    """Save a value for each statement row whose label is a known field, in each column.

    Unknown labels go to the LLM; a value it proposes is saved only when an accounting check
    confirms it. Rows that give no value are kept on their page with the reason, and with
    the field the LLM suggested when no check could test it.
    """
    session.execute(delete(ExtractedValue).where(ExtractedValue.document_id == document.id))
    statement_type = statement_type_of(session, document)
    pages = session.scalars(
        select(Page)
        .where(Page.document_id == document.id, Page.statement_type.not_in([OTHER, NOTES]))
        .order_by(Page.number)
    ).all()
    for page in pages:
        columns = columns_of(page)
        if columns:
            page.raw_tables = [join_signs(table, columns) for table in page.raw_tables or []]
    inputs = [
        (page.number, page.statement_type, page.raw_tables or [], columns_of(page))
        for page in pages
    ]
    mapping = map_statements(inputs, statement_type)
    proposals = ask_llm(mapping, inputs, statement_type, document)

    values = [(value, "rule") for value in mapping.values]
    suggested = {}  # id of an unmatched row -> field the LLM suggested, no check could test it
    for proposal, status in proposals:
        if status == CONFIRMED:
            values += [(value, "llm") for value in proposal.values]
            mapping.unmatched.remove(proposal.row)
        else:
            suggested[id(proposal.row)] = proposal.field
    for value, source in values:
        session.add(
            ExtractedValue(
                document_id=document.id,
                field=value.field,
                period_end=value.column.period_end,
                column_type=value.column.type,
                value=value.value,
                raw_text=value.raw_text,
                page_number=value.page,
                position={"box": value.position} if value.position else None,
                source=source,
            )
        )
    for page in pages:
        page.unmatched_rows = [
            row.as_json()
            | ({"suggested_field": suggested[id(row)]} if id(row) in suggested else {})
            for row in mapping.unmatched
            if row.page == page.number
        ]


def run_checks(session: Session, document: Document) -> None:
    """Run the automatic checks on the document's values and save what each one found.

    Every value gets its check status (passed, failed, unchecked); the reasons are saved in
    check_result, one row per check and column, for the analyst and for monitoring.
    """
    session.execute(delete(CheckResult).where(CheckResult.document_id == document.id))
    statement_type = statement_type_of(session, document)
    page_texts = dict(
        session.execute(select(Page.number, Page.text).where(Page.document_id == document.id)).all()
    )
    saved = session.scalars(
        select(ExtractedValue).where(ExtractedValue.document_id == document.id)
    ).all()
    values = [
        CheckedValue(
            value.field,
            value.period_end,
            value.column_type,
            value.value,
            value.raw_text,
            page_texts.get(value.page_number) or "",
            value.source,
        )
        for value in saved
    ]
    outcomes = checks.run_checks(statement_type, values, document.unit)
    for outcome in outcomes:
        session.add(
            CheckResult(
                document_id=document.id,
                check=outcome.check,
                period_end=outcome.period_end,
                column_type=outcome.column_type,
                fields=list(outcome.fields),
                passed=outcome.passed,
                detail=outcome.detail,
            )
        )
    for row, value in zip(saved, values, strict=True):
        row.check_status = checks.value_status(value, outcomes)


def ask_llm(mapping, inputs, statement_type: StatementType, document: Document) -> list:
    """The LLM proposals for the unknown rows, with their status. When the LLM cannot be
    reached, the rows stay unmatched and the document gets a warning for the analyst."""
    for attempt in range(1, LLM_ATTEMPTS + 1):
        try:
            return map_unknown_rows(mapping, inputs, statement_type, label_mapper(statement_type))
        except (ConnectionError, ollama.ResponseError) as error:
            log.warning("LLM attempt %d failed: %s", attempt, error)
    document.warnings = [*(document.warnings or []), LLM_UNAVAILABLE]
    return []


def columns_of(page: Page) -> list[Column] | None:
    """The columns saved by the metadata step, back as Column objects."""
    if not page.columns:
        return None
    return [
        Column(item["type"], date.fromisoformat(item["period_end"]) if item["period_end"] else None)
        for item in page.columns
    ]


Step = Callable[[Session, Document], None]


def embedder():
    """The Ollama client that computes embeddings (replaced by a fake one in tests)."""
    return ollama.Client(settings.ollama_url)


def index_notes(session: Session, document: Document) -> None:
    """Split the notes pages into passages and save them with their embedding, for the
    agent's search. Without the embedding model, they are saved for search by words."""
    session.execute(delete(NoteChunk).where(NoteChunk.document_id == document.id))
    pages = session.scalars(
        select(Page)
        .where(Page.document_id == document.id, Page.statement_type == NOTES)
        .order_by(Page.number)
    ).all()
    passages = notes.split_notes([(page.number, page.text or "") for page in pages])
    if not passages:
        return
    vectors = notes.embed(
        [passage.searchable for passage in passages], embedder(), settings.embedding_model
    )
    if vectors is None:
        document.warnings = [*(document.warnings or []), NOTES_NOT_EMBEDDED]
    for index, passage in enumerate(passages):
        session.add(
            NoteChunk(
                document_id=document.id,
                page_number=passage.page_number,
                heading=passage.heading,
                text=passage.text,
                embedding=vectors[index] if vectors else None,
            )
        )


STEPS: list[tuple[str, Step]] = [
    ("check_file", check_file),
    ("detect_pages", detect_pages),
    ("read_digital_pages", read_digital_pages),
    ("read_scanned_pages", read_scanned_pages),
    ("detect_statements", detect_statements),
    ("read_note_tables", read_note_tables),
    ("detect_metadata", detect_document_metadata),
    ("map_values", map_values),
    ("run_checks", run_checks),
    ("index_notes", index_notes),
]
