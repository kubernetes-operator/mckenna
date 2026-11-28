import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from makenna.db.models import Base, Product, Publication, Report, ReportRevision


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture()
def make_publication(session):
    def _make(slug="weekly-2026-48"):
        rep = Report(kind="weekly", issue_key=slug)
        session.add(rep)
        session.flush()
        rev = ReportRevision(report_id=rep.id, revision_no=1, snapshot_manifest={}, status="approved",
                             author="editor@example.test", content_hash="0" * 64)
        session.add(rev)
        session.flush()
        pub = Publication(report_id=rep.id, revision_id=rev.id, slug=slug)
        return pub
    return _make


@pytest.fixture()
def demo_product(session):
    # FIXTURE product: deliberately fictional, no real vendor lifecycle data in tests.
    p = Product(slug="fixture-os", name="FIXTURE OS", category="os", enabled=True)
    session.add(p)
    session.flush()
    return p


TODAY = date(2026, 11, 28)
