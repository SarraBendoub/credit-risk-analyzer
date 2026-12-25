from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from credit_risk.config import settings

EXPECTED_TABLES = {
    "company",
    "document",
    "page",
    "extracted_value",
    "correction",
    "note_chunk",
    "job",
    "step_run",
    "report",
}


def test_migrations_create_all_tables():
    command.upgrade(Config("alembic.ini"), "head")
    tables = set(inspect(create_engine(settings.database_url)).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_models_match_migrations():
    command.check(Config("alembic.ini"))
