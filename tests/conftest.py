"""
Shared pytest fixtures.
Uses a real connection to rbi_macro database.
Tests are read-only — they never modify data.
"""
import sys
import os
import pytest

sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'ingestion'))
from db import get_engine


@pytest.fixture(scope="session")
def engine():
    """Single engine reused across all tests in the session."""
    return get_engine()


@pytest.fixture(scope="session")
def db_conn(engine):
    """Single connection for read-only validation queries."""
    with engine.connect() as conn:
        yield conn