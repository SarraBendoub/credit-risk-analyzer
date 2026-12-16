"""Shared test setup: the tests use their own database, never the development one."""

import os

import pytest
from alembic import command
from alembic.config import Config

os.environ["CREDIT_RISK_DATABASE_URL"] = (
    "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk_test"
)


@pytest.fixture(scope="session", autouse=True)
def database_tables():
    """Create the tables in the test database once, before all tests."""
    command.upgrade(Config("alembic.ini"), "head")
