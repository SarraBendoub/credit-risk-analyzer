"""The REST API: the single entry point of the application."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from credit_risk.config import settings
from credit_risk.db.models import Document, Job
from credit_risk.db.session import get_session
from credit_risk.storage import compute_hash, save_file

app = FastAPI(title="Credit Risk Analyzer")


@app.post("/documents", status_code=201)
def upload_document(file: UploadFile, session: Annotated[Session, Depends(get_session)]) -> dict:
    """Save a PDF and queue it for processing."""
    content = file.file.read()
    if not content.startswith(b"%PDF"):
        raise HTTPException(422, "The file is not a PDF.")

    file_hash = compute_hash(content)
    existing = session.scalar(select(Document).where(Document.file_hash == file_hash))
    if existing is not None:
        raise HTTPException(409, f"This file was already uploaded as document {existing.id}.")

    path = save_file(content, file_hash, settings.storage_dir)
    document = Document(file_path=path.as_posix(), file_hash=file_hash)
    session.add(document)
    session.flush()
    session.add(Job(document_id=document.id))
    session.commit()
    return {"document_id": document.id, "status": document.status}
