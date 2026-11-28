"""Alembic upgrade/downgrade safety + schema parity with ORM models."""
import os
from datetime import date

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from makenna.db.models import Base

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def cfg(url):
    c = Config(os.path.join(ROOT, "alembic.ini"))
    c.cmd_opts = None
    c.set_main_option("script_location", os.path.join(ROOT, "migrations"))
    os.environ["DATABASE_URL"] = url
    return c


@pytest.fixture()
def sqlite_url(tmp_path, monkeypatch):
    monkeypatch.delenv("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE", raising=False)
    old = os.environ.get("DATABASE_URL")
    yield f"sqlite:///{tmp_path / 'm.db'}"
    if old is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = old


def _diff(url):
    eng = sa.create_engine(url)
    with eng.connect() as conn:
        mc = MigrationContext.configure(conn, opts={"compare_type": False})
        diffs = compare_metadata(mc, Base.metadata)
    eng.dispose()
    return diffs


def test_upgrade_head_matches_models(sqlite_url):
    command.upgrade(cfg(sqlite_url), "head")
    diffs = [d for d in _diff(sqlite_url) if not (isinstance(d, tuple) and d[0] in ("add_index", "remove_index"))]
    assert diffs == []


def test_v03_tables_exist(sqlite_url):
    command.upgrade(cfg(sqlite_url), "head")
    insp = sa.inspect(sa.create_engine(sqlite_url))
    for t in ("branding_revisions", "branding_settings", "mail_settings", "recipients", "recipient_groups",
              "recipient_group_memberships", "mail_suppressions", "mail_campaigns", "mail_outbox", "mail_attempts",
              "lifecycle_backfill_runs"):
        assert insp.has_table(t), t
    cols = {c["name"] for c in insp.get_columns("publications")}
    assert "branding_revision_id" in cols


def test_upgrade_from_0001_preserves_existing_rows(sqlite_url):
    c = cfg(sqlite_url)
    command.upgrade(c, "0001_core_baseline")
    eng = sa.create_engine(sqlite_url)
    with eng.begin() as conn:
        conn.execute(sa.text("INSERT INTO products (id, slug, name, category, enabled) "
                             "VALUES ('00000000000000000000000000000001','fixture-os','FIXTURE OS','os',1)"))
        for i, (end, url) in enumerate([(None, None), ("2023-01-31", "https://vendor.example.test/x"),
                                        ("2023-02-28", None)]):
            conn.execute(sa.text(
                "INSERT INTO lifecycle_records (id, product_id, branch, phase, end_date, precision, status, "
                "evidence_url, recorded_at) VALUES (:id, '00000000000000000000000000000001', :b, 'general', :e, "
                "'day', 'unknown', :u, '2026-11-28 00:00:00')"),
                {"id": f"{i + 10:032d}", "b": f"b{i}", "e": end, "u": url})
    command.upgrade(c, "head")
    with eng.connect() as conn:
        rows = conn.execute(sa.text("SELECT branch, end_date, provenance, calculation_basis FROM lifecycle_records "
                                    "ORDER BY branch")).all()
    assert len(rows) == 3
    assert rows[0][2] == "unknown" and rows[0][1] is None
    assert rows[1][2] == "official" and str(rows[1][1]) == "2023-01-31"
    assert rows[2][2] == "calculated" and rows[2][3].startswith("LEGACY") and str(rows[2][1]) == "2023-02-28"


def test_downgrade_refused_without_flag(sqlite_url, monkeypatch):
    c = cfg(sqlite_url)
    command.upgrade(c, "head")
    with pytest.raises(RuntimeError, match="destructive downgrade refused"):
        command.downgrade(c, "0001_core_baseline")
    monkeypatch.setenv("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE", "1")
    command.downgrade(c, "0001_core_baseline")
    command.upgrade(c, "head")  # round-trip works


def test_offline_postgresql_sql_renders(sqlite_url, capsys):
    """`alembic upgrade head --sql` for PostgreSQL review before production apply (no DB connection)."""
    command.upgrade(cfg("postgresql://review@localhost/none"), "head", sql=True)
    out = capsys.readouterr().out
    assert "CREATE TABLE mail_outbox" in out and "CREATE TABLE branding_revisions" in out
    assert "ALTER TABLE publications ADD COLUMN branding_revision_id UUID" in out
    assert "CREATE TRIGGER trg_lifecycle_no_delete" in out
    assert "DELETE FROM" not in out and "DROP TABLE" not in out


@pytest.mark.postgres
@pytest.mark.skipif(not os.environ.get("MAKENNA_TEST_PG_URL"), reason="set MAKENNA_TEST_PG_URL to run on PostgreSQL")
def test_postgres_upgrade_and_no_delete_trigger():
    url = os.environ["MAKENNA_TEST_PG_URL"]
    command.upgrade(cfg(url), "head")
    assert [d for d in _diff(url) if not (isinstance(d, tuple) and d[0] in ("add_index", "remove_index"))] == []
    eng = sa.create_engine(url)
    with eng.begin() as conn:
        conn.execute(sa.text("INSERT INTO products (id, slug, name, category, enabled) VALUES "
                             "('00000000-0000-0000-0000-0000000000aa','pg-fixture','PG FIXTURE','os',true)"))
        conn.execute(sa.text("INSERT INTO lifecycle_records (id, product_id, branch, phase, precision, status, "
                             "recorded_at, date_kind, provenance, content_hash) VALUES "
                             "('00000000-0000-0000-0000-0000000000bb','00000000-0000-0000-0000-0000000000aa','1',"
                             "'general','day','unknown',now(),'unknown','unknown','')"))
    with pytest.raises(sa.exc.DBAPIError, match="retained long-term"):
        with eng.begin() as conn:
            conn.execute(sa.text("DELETE FROM lifecycle_records"))
