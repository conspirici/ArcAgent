"""
docs/gap_closure_plan.md Phase 5: shared fixtures for the core business-logic
test suite. Runs against a real PostgreSQL database — this project has one
and only one database engine (Postgres), and no code path anywhere should
run against anything else, including tests. A dedicated `arcagent_test`
database is provisioned on the same Postgres server the app already uses
(same host/user/password as `DATABASE_URL`, swapped db name), so the suite
never touches real dev/prod data.

Isolation: each test gets its own connection wrapped in an outer transaction
plus a SAVEPOINT that's transparently restarted after every `session.commit()`
the code under test performs (the standard SQLAlchemy recipe for testing
code that calls commit()) — so a full test run's writes never persist, without
needing to recreate the schema between tests.
"""
import os

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker

from backend.app.core.models import Base


def _test_database_url() -> str:
    override = os.getenv("TEST_DATABASE_URL")
    if override:
        return override
    from backend.app.core.settings import settings

    url = make_url(settings.database_url)
    # str(url) masks the password as "***" (SQLAlchemy's default logging
    # safety behavior) — render_as_string(hide_password=False) is required
    # to get back a string that will actually authenticate.
    return url.set(database="arcagent_test").render_as_string(hide_password=False)


def _ensure_test_database_exists(test_url: str) -> None:
    url = make_url(test_url)
    dbname = url.database
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": dbname}
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    finally:
        admin_engine.dispose()


@pytest.fixture(scope="session")
def _engine():
    test_url = _test_database_url()
    _ensure_test_database_exists(test_url)
    engine = create_engine(test_url)
    # drop_all before create_all: create_all only adds missing tables, never
    # missing columns on ones that already exist, so a persistent arcagent_test
    # database silently drifts out of sync every time a column is added to an
    # existing model (e.g. EmailMessage.matched_entity_kind) — this is a
    # disposable test-only database (see module docstring), so paying a full
    # rebuild every session is cheap insurance against that drift.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(_engine):
    connection = _engine.connect()
    outer_transaction = connection.begin()
    Session = sessionmaker(bind=connection)
    session = Session()
    session.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(sess, transaction):
        if transaction.nested and not transaction._parent.nested:
            sess.begin_nested()

    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()
