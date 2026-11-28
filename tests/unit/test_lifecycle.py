"""EOS history tests. All data is FIXTURE (fictional product, example.test URLs) — no real vendor dates."""
from datetime import date

import pytest

from makenna.db.models import LifecycleRecord
from makenna.lifecycle import history as h
from tests.conftest import TODAY

EVID = "https://vendor.example.test/lifecycle"


def obs(branch, phase="general", end=None, prov="official", kind="actual", **kw):
    if end is None and prov != "unknown":
        prov, kind = "unknown", "unknown"
    return h.Observation(product_slug="fixture-os", branch=branch, phase=phase, end_date=end, provenance=prov,
                         date_kind=kind, evidence_url=EVID if prov != "unknown" else kw.pop("evidence_url", None), **kw)


# ---------------------------------------------------------------- window
def test_window_default_five_years():
    assert h.default_window(TODAY) == (date(2021, 11, 28), date(2026, 11, 28))


def test_window_leap_day():
    assert h.years_before(date(2024, 2, 29), 5) == date(2019, 2, 28)
    assert h.years_before(date(2028, 2, 29), 4) == date(2024, 2, 29)


# ---------------------------------------------------------------- validation (no guessing)
def test_unknown_must_not_carry_date():
    with pytest.raises(h.LifecycleError):
        h.Observation("fixture-os", "1", "general", date(2025, 1, 1), "unknown", "unknown").validate()


def test_official_requires_https_evidence():
    with pytest.raises(h.LifecycleError):
        h.Observation("fixture-os", "1", "general", date(2025, 1, 1), "official", "actual").validate()
    with pytest.raises(h.LifecycleError):
        h.Observation("fixture-os", "1", "general", date(2025, 1, 1), "official", "actual",
                      evidence_url="http://vendor.example.test/x").validate()


def test_calculated_requires_basis():
    with pytest.raises(h.LifecycleError):
        obs("1", end=date(2025, 1, 1), prov="calculated").validate()
    obs("1", end=date(2025, 1, 1), prov="calculated", calculation_basis="release + 36 months per policy §2").validate()


def test_db_constraint_blocks_guessed_dates(session, demo_product):
    session.add(LifecycleRecord(product_id=demo_product.id, branch="9", phase="general", end_date=date(2024, 1, 1),
                                provenance="unknown"))
    with pytest.raises(Exception):
        session.flush()
    session.rollback()


# ---------------------------------------------------------------- append-only / revision
def test_append_only_revision(session, demo_product):
    assert h.record_observation(session, obs("1", end=date(2023, 6, 30)), today=TODAY) == "added"
    assert h.record_observation(session, obs("1", end=date(2023, 6, 30)), today=TODAY) == "unchanged"
    assert h.record_observation(session, obs("1", end=date(2023, 12, 31)), today=TODAY) == "revised"
    rows = session.query(LifecycleRecord).filter_by(branch="1").all()
    assert len(rows) == 2  # old fact retained
    old = [r for r in rows if r.superseded_by_id][0]
    assert old.end_date == date(2023, 6, 30)


def test_phases_and_editions_are_separate_rows(session, demo_product):
    h.record_observation(session, obs("2", "general", date(2024, 4, 30)), today=TODAY)
    h.record_observation(session, obs("2", "security", date(2026, 4, 30)), today=TODAY)
    h.record_observation(session, obs("2", "extended", date(2029, 4, 30), support_conditions="paid subscription"),
                         today=TODAY)
    h.record_observation(session, obs("2", "general", date(2025, 4, 30), edition="Enterprise"), today=TODAY)
    assert session.query(LifecycleRecord).filter_by(branch="2").count() == 4


# ---------------------------------------------------------------- search + CSV
@pytest.fixture()
def dataset(session, demo_product):
    data = [
        obs("old", end=date(2021, 11, 27)),      # 1 day before window -> excluded by default
        obs("edge", end=date(2021, 11, 28)),     # boundary -> included
        obs("mid", end=date(2024, 2, 29)),
        obs("today", end=date(2026, 11, 28)),    # ends today -> expired
        obs("future", end=date(2027, 5, 31), kind="planned"),
        obs("calc", end=date(2025, 1, 31), prov="calculated", calculation_basis="policy: +24 months"),
        obs("nodate"),                           # Unknown
    ]
    for o in data:
        h.record_observation(session, o, today=TODAY)
    return session


def branches(rows):
    return [r["branch"] for r in rows]


def test_expired_default_window_and_order(dataset):
    rows = h.search(dataset, h.LifecycleQuery(status="expired"), today=TODAY)
    assert branches(rows) == ["today", "calc", "mid", "edge"]  # end date descending, 'old' excluded


def test_custom_range_includes_older_history(dataset):
    rows = h.search(dataset, h.LifecycleQuery(status="expired", end_from=date(2015, 1, 1)), today=TODAY)
    assert "old" in branches(rows)  # retained beyond 5y; window is only a search default


def test_status_filters(dataset):
    assert branches(h.search(dataset, h.LifecycleQuery(status="unknown"), today=TODAY)) == ["nodate"]
    assert branches(h.search(dataset, h.LifecycleQuery(status="active"), today=TODAY)) == ["future"]
    all_rows = branches(h.search(dataset, h.LifecycleQuery(status="all"), today=TODAY))
    assert all_rows[-1] == "nodate" and "old" not in all_rows and "future" in all_rows


def test_rows_carry_evidence_and_provenance(dataset):
    rows = h.search(dataset, h.LifecycleQuery(status="all"), today=TODAY)
    calc = next(r for r in rows if r["branch"] == "calc")
    assert calc["provenance"] == "calculated" and calc["calculation_basis"]
    assert all(r["source_url"] == EVID for r in rows if r["end_date"])
    assert next(r for r in rows if r["branch"] == "nodate")["status"] == "unknown"


def test_csv_matches_filter(dataset):
    q = h.LifecycleQuery(status="expired", phases=("general",))
    rows = h.search(dataset, q, today=TODAY)
    csv_text = h.to_csv(rows)
    lines = csv_text.lstrip("﻿").strip().split("\n")
    assert lines[0].split(",")[:3] == ["product", "branch", "phase"] and len(lines) - 1 == len(rows)
    assert "source_url" in lines[0] and EVID in csv_text


def test_csv_formula_injection_guard():
    out = h.to_csv([{"product": "=cmd()", "branch": "+1"}])
    assert "'=cmd()" in out and "'+1" in out


def test_superseded_hidden_unless_history(dataset):
    h.record_observation(dataset, obs("mid", end=date(2024, 3, 31)), today=TODAY)
    cur = h.search(dataset, h.LifecycleQuery(status="expired", q="mid"), today=TODAY)
    hist = h.search(dataset, h.LifecycleQuery(status="expired", q="mid", include_history=True), today=TODAY)
    assert len(cur) == 1 and cur[0]["end_date"] == "2024-03-31" and len(hist) == 2


# ---------------------------------------------------------------- backfill runs
class FixtureAdapter:
    name = "fixture-lifecycle-table"

    def __init__(self, items, fail=False):
        self.items, self.fail = items, fail

    def observations(self, product_slug, start, end):
        if self.fail:
            raise ConnectionError("fixture source down")
        return list(self.items)


def test_backfill_idempotent_and_rerun_safe(session, demo_product):
    ad = FixtureAdapter([obs("a", end=date(2022, 1, 31)), obs("b")])
    r1 = h.run_backfill(session, adapters=[ad], products=["fixture-os"], today=TODAY, mode="initial",
                        triggered_by="admin", idempotency_key="init-1")
    assert (r1.status, r1.records_added, r1.range_start) == ("succeeded", 2, date(2021, 11, 28))
    assert h.run_backfill(session, adapters=[ad], products=["fixture-os"], today=TODAY, mode="initial",
                          triggered_by="admin", idempotency_key="init-1").id == r1.id
    r2 = h.run_backfill(session, adapters=[ad], products=["fixture-os"], today=TODAY, mode="incremental",
                        triggered_by="scheduler", idempotency_key="weekly-2026-48")
    assert (r2.records_added, r2.records_unchanged) == (0, 2)
    assert session.query(LifecycleRecord).count() == 2


def test_backfill_partial_and_gaps(session, demo_product):
    bad = h.Observation("fixture-os", "x", "general", date(2023, 1, 1), "official", "actual")  # no evidence
    good = FixtureAdapter([obs("a", end=date(2022, 1, 31)), bad])
    down = FixtureAdapter([], fail=True)
    run = h.run_backfill(session, adapters=[good, down], products=["fixture-os"], today=TODAY, mode="manual",
                         triggered_by="admin", idempotency_key="m1")
    assert run.status == "partial" and run.records_added == 1
    reasons = {g["reason"] for g in run.gaps}
    assert "source failed" in reasons and any("evidence" in r for r in reasons)


def test_backfill_custom_range_validation(session, demo_product):
    with pytest.raises(h.LifecycleError):
        h.run_backfill(session, adapters=[], products=[], today=TODAY, mode="manual", triggered_by="a",
                       idempotency_key="bad", range_start=date(2026, 1, 1), range_end=date(2025, 1, 1))


def test_backfill_without_product_selection_is_never_a_silent_success(session, demo_product):
    """Regression (E2E 2026-11-29): empty selection returned 'succeeded' with no gaps."""
    run = h.run_backfill(session, adapters=[], products=[], today=TODAY, mode="initial", triggered_by="a",
                         idempotency_key="bf-empty-1")
    assert run.status == "partial"
    assert run.gaps == [{"product": "fixture-os", "reason": "no official source adapter configured"}]


def test_backfill_with_no_products_at_all_reports_gap(session):
    run = h.run_backfill(session, adapters=[], products=[], today=TODAY, mode="initial", triggered_by="a",
                         idempotency_key="bf-empty-2")
    assert run.status == "partial" and run.gaps[0]["reason"] == "no products selected or enabled"
