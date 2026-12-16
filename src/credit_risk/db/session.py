"""Database connection shared by the API and the worker."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from credit_risk.config import settings

engine = create_engine(settings.database_url)
SessionLocal = sessionmaker(engine)


def get_session() -> Iterator[Session]:
    """Give one database session to a request, and close it afterwards."""
    with SessionLocal() as session:
        yield session
