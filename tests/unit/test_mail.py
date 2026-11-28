import os
import stat
import sys
import textwrap
from datetime import timedelta

import pytest

from makenna.config import Settings
from makenna.db.models import MailAttempt, MailOutbox, utcnow
from makenna.mail import outbox as ob
from makenna.mail import recipients as rc
from makenna.mail.message import MailValidationError, RenderedMail, build_message, normalize_email, stable_message_id
from makenna.mail.transports import (ACCEPTED, PERMANENT, TEMPORARY, UNKNOWN, MockTransport, RealMailNotAllowed,
                                     SendmailTransport, SendResult, build_transport)

SECRET = b"s" * 32
RENDER = lambda camp: RenderedMail(subject="PLAYCE TECH WEEKLY", html="<p>hi</p>", text="hi")  # noqa: E731


# ----------------------------------------------------------------- defaults / gating
def test_env_defaults_are_off(monkeypatch):
    for k in ("MAIL_ENABLED", "MAIL_AUTO_SEND", "MAIL_TRANSPORT", "MAKENNA_ALLOW_REAL_MAIL"):
        monkeypatch.delenv(k, raising=False)
    s = Settings.from_env()
    assert (s.mail_enabled, s.mail_auto_send, s.mail_transport, s.allow_real_mail) == (False, False, "mock", False)


def test_db_defaults_are_off(session):
    m = ob.mail_settings(session)
    assert (m.enabled, m.auto_send, m.transport) == (False, False, "mock")


def test_real_transport_requires_all_gates(session, monkeypatch):
    monkeypatch.setenv("MAIL_ENABLED", "false")
    m = ob.mail_settings(session)
    m.transport, m.enabled, m.host = "smtp_relay", True, "relay.example.test"
    with pytest.raises(RealMailNotAllowed):
        build_transport(m, Settings.from_env(), campaign_approved=True)
    monkeypatch.setenv("MAIL_ENABLED", "true")
    with pytest.raises(RealMailNotAllowed):
        build_transport(m, Settings.from_env(), campaign_approved=False)
    m.enabled = False
    with pytest.raises(RealMailNotAllowed):
        build_transport(m, Settings.from_env(), campaign_approved=True)
    m.transport = "mock"
    assert isinstance(build_transport(m, Settings.from_env(), campaign_approved=False), MockTransport)


def test_smtp_password_not_in_repr(session, monkeypatch):
    monkeypatch.setenv("MAIL_ENABLED", "true")
    monkeypatch.setenv("SMTP_PASSWORD", "hunter2-not-real")
    m = ob.mail_settings(session)
    m.transport, m.enabled, m.host = "smtp_relay", True, "relay.example.test"
    t = build_transport(m, Settings.from_env(), campaign_approved=True)
    assert "hunter2" not in repr(t)


# ----------------------------------------------------------------- message / injection
@pytest.mark.parametrize("bad", ["a@b", "a\r\nBcc: x@y.test@z.test", "-oQ/tmp@x.test", "a..b@x.test", "a@-x.test",
                                 "x@y.test\nBcc: z@q.test", "a@b@c.test", ""])
def test_bad_addresses(bad):
    with pytest.raises(MailValidationError):
        normalize_email(bad)


def test_normalize_lowercases_domain():
    assert normalize_email(" User@Example.TEST ") == "user@example.test"


def test_subject_injection_rejected():
    with pytest.raises(MailValidationError):
        build_message(sender_name=None, sender_address="n@example.test", reply_to=None, to="a@example.test",
                      message_id="<x@y>", mail=RenderedMail("hi\r\nBcc: evil@x.test", "<p/>", "t"), unsubscribe_url=None)


def test_message_individual_envelope_and_parts():
    msg = build_message(sender_name="Playce Tech", sender_address="n@example.test", reply_to="r@example.test",
                        to="a@example.test", message_id="<m@example.test>",
                        mail=RenderedMail("S", "<img src='cid:brand-logo'>", "text", logo_png=b"\x89PNG..", pdf=b"%PDF"),
                        unsubscribe_url="https://portal.example.test/u/tok")
    assert msg["To"] == "a@example.test" and msg["Bcc"] is None and msg["Cc"] is None
    assert msg["Message-ID"] == "<m@example.test>" and msg["List-Unsubscribe"].startswith("<https://")
    types = [p.get_content_type() for p in msg.walk()]
    assert {"text/plain", "text/html", "image/png", "application/pdf"} <= set(types)


def test_stable_message_id():
    a = stable_message_id("pub", "a@example.test", "production", "example.test")
    assert a == stable_message_id("pub", "a@example.test", "production", "example.test")
    assert a != stable_message_id("pub", "a@example.test", "test", "example.test")


# ----------------------------------------------------------------- recipients
def test_csv_import_dedupe_and_invalid(session):
    g = rc.get_or_create_group(session, "weekly", "주간", "weekly")
    data = "email,name\nA@Example.test,에이\na@example.test,dup\nbad-address,x\nb@example.test,\n".encode("utf-8-sig")
    rep = rc.import_csv(session, data, g, consent="subscribed")
    assert (rep.added, rep.duplicates_in_file, len(rep.invalid)) == (2, 1, 1)
    assert rep.invalid == [(4, "invalid address")]  # line number only, address not echoed
    assert len(rc.deliverable_members(session, g)) == 2
    rep2 = rc.import_csv(session, data, g)
    assert rep2.added == 0 and rep2.existing == 2


def test_csv_requires_email_header(session):
    g = rc.get_or_create_group(session, "weekly", "주간", "weekly")
    with pytest.raises(MailValidationError):
        rc.import_csv(session, b"mail\nx@y.test\n", g)


def test_unsubscribe_token_roundtrip_and_forgery():
    tok = rc.make_unsubscribe_token(SECRET, "a@example.test", now=1_000_000)
    assert rc.verify_unsubscribe_token(SECRET, tok, now=1_000_100) == "a@example.test"
    assert rc.verify_unsubscribe_token(b"x" * 32, tok, now=1_000_100) is None
    body, sig = tok.split(".")
    assert rc.verify_unsubscribe_token(SECRET, body + "." + sig[:-2] + "AA", now=1_000_100) is None
    assert rc.verify_unsubscribe_token(SECRET, tok, now=1_000_000 + rc.TOKEN_TTL_SECONDS + 1) is None
    assert rc.verify_unsubscribe_token(SECRET, "garbage", now=1) is None


# ----------------------------------------------------------------- campaigns / outbox
@pytest.fixture()
def world(session, make_publication):
    pub = make_publication()
    session.add(pub)
    s = ob.mail_settings(session)
    s.sender_address, s.sender_name = "newsletter@example.test", "Playce Tech"
    weekly = rc.get_or_create_group(session, "weekly", "주간", "weekly")
    sec = rc.get_or_create_group(session, "security", "긴급", "security")
    test = rc.get_or_create_group(session, "test", "테스트", "test")
    for i in range(3):
        r, _ = rc.upsert_recipient(session, f"u{i}@example.test", consent="subscribed")
        rc.add_member(session, weekly, r)
    p, _ = rc.upsert_recipient(session, "pending@example.test", consent="pending")
    rc.add_member(session, weekly, p)
    t, _ = rc.upsert_recipient(session, "qa@example.test", consent="subscribed")
    rc.add_member(session, test, t)
    session.flush()
    return session, pub, weekly, sec, test


def _campaign(session, pub, group, mode="production", key="k1", who="publisher-a"):
    return ob.create_campaign(session, publication=pub, group=group, mode=mode, requested_by=who, idempotency_key=key)


def test_campaign_requires_approval_and_count(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    assert c.status == "pending_approval" and c.expected_count == 3  # pending consent excluded
    assert session.query(MailOutbox).count() == 0  # nothing queued before approval
    with pytest.raises(ob.CampaignError, match="own"):
        ob.approve_and_enqueue(session, c, approver="publisher-a", confirmed_count=3, sender_domain="example.test")
    with pytest.raises(ob.CampaignError, match="count"):
        ob.approve_and_enqueue(session, c, approver="publisher-b", confirmed_count=4, sender_domain="example.test")
    assert ob.approve_and_enqueue(session, c, approver="publisher-b", confirmed_count=3, sender_domain="example.test") == 3


def test_group_mode_separation(world):
    session, pub, weekly, sec, test = world
    with pytest.raises(ob.CampaignError):
        _campaign(session, pub, test, mode="production")
    with pytest.raises(ob.CampaignError):
        _campaign(session, pub, weekly, mode="test")


def test_duplicate_request_idempotent(world):
    session, pub, weekly, *_ = world
    c1 = _campaign(session, pub, weekly, key="same")
    c2 = _campaign(session, pub, weekly, key="same")
    assert c1.id == c2.id
    ob.approve_and_enqueue(session, c1, approver="p2", confirmed_count=3, sender_domain="example.test")
    # second campaign for same publication/group under a new key: no duplicate outbox rows
    c3 = _campaign(session, pub, weekly, key="other")
    assert ob.approve_and_enqueue(session, c3, approver="p2", confirmed_count=3, sender_domain="example.test") == 0
    assert session.query(MailOutbox).count() == 3


def test_mock_send_accepts_and_completes(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    t = MockTransport()
    counts = ob.process_due(session, t, RENDER)
    assert counts[ACCEPTED] == 3 and c.status == "completed"
    assert {rcpt for _, rcpt, _ in t.sent} == {"u0@example.test", "u1@example.test", "u2@example.test"}
    assert all(m["To"] == rcpt for _, rcpt, m in t.sent)
    assert pub.withdrawn_at is None


def test_temporary_backoff_then_limit(world):
    session, pub, weekly, *_ = world
    ob.mail_settings(session).max_attempts = 2
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    t = MockTransport(script=[SendResult(TEMPORARY, 421, "busy")] * 3 + [SendResult(TEMPORARY, 421, "busy")] * 3)
    now = utcnow()
    ob.process_due(session, t, RENDER, now=now)
    rows = session.query(MailOutbox).all()
    assert all(r.status == "queued" and r.attempts == 1 for r in rows)
    assert ob.process_due(session, t, RENDER, now=now)[TEMPORARY] == 0  # not due yet (backoff)
    ob.process_due(session, t, RENDER, now=now + timedelta(hours=1))
    assert all(r.status == "failed" and r.attempts == 2 for r in rows)
    assert c.status == "partial" and pub.withdrawn_at is None  # failure does not touch publication
    assert session.query(MailAttempt).count() == 6



def test_rate_per_minute_defers_excess(world):
    session, pub, weekly, *_ = world
    ob.mail_settings(session).rate_per_minute = 2
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    t = MockTransport()
    now = utcnow()
    counts = ob.process_due(session, t, RENDER, now=now)
    assert counts[ACCEPTED] == 2 and counts["deferred_by_rate"] == 1 and len(t.sent) == 2
    # same window: budget exhausted, nothing sent, remaining row still queued (not failed)
    assert ob.process_due(session, t, RENDER, now=now + timedelta(seconds=30))[ACCEPTED] == 0
    assert session.query(MailOutbox).filter_by(status="queued").count() == 1
    ob.process_due(session, t, RENDER, now=now + timedelta(seconds=61))
    assert len(t.sent) == 3 and c.status == "completed"

def test_permanent_failure_and_manual_retry(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    t = MockTransport(script=[SendResult(PERMANENT, 550, "no such user")])
    ob.process_due(session, t, RENDER)
    failed = session.query(MailOutbox).filter_by(status="failed").one()
    ob.retry_failed(session, failed.id, actor="p2")
    ob.process_due(session, MockTransport(), RENDER)
    assert failed.status == "accepted" and c.status == "completed"


def test_unknown_is_never_auto_resent(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    t = MockTransport(script=[SendResult(UNKNOWN, error="disconnect after DATA")])
    ob.process_due(session, t, RENDER)
    unk = session.query(MailOutbox).filter_by(status="unknown").one()
    t2 = MockTransport()
    ob.process_due(session, t2, RENDER, now=utcnow() + timedelta(days=1))
    assert unk.status == "unknown" and all(r != unk.recipient_email for _, r, _ in t2.sent)
    with pytest.raises(ob.CampaignError, match="unknown"):
        ob.retry_failed(session, unk.id, actor="p2")
    ob.retry_failed(session, unk.id, actor="p2", confirm_unknown=True)
    assert unk.status == "queued"


def test_unsubscribe_after_enqueue_is_suppressed(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    email = rc.verify_unsubscribe_token(SECRET, rc.make_unsubscribe_token(SECRET, "u1@example.test"))
    rc.suppress(session, email, "unsubscribe")
    t = MockTransport()
    counts = ob.process_due(session, t, RENDER)
    assert counts["suppressed"] == 1 and "u1@example.test" not in {r for _, r, _ in t.sent}
    with pytest.raises(ob.CampaignError):
        ob.retry_failed(session, session.query(MailOutbox).filter_by(recipient_email="u1@example.test").one().id, actor="x")


def test_history_has_no_secrets(world):
    session, pub, weekly, *_ = world
    c = _campaign(session, pub, weekly)
    ob.approve_and_enqueue(session, c, approver="p2", confirmed_count=3, sender_domain="example.test")
    ob.process_due(session, MockTransport(), RENDER)
    h = ob.campaign_history(session)[0]
    assert h["by_status"] == {"accepted": 3} and h["requested_by"] == "publisher-a" and h["approved_by"] == "p2"
    assert "password" not in str(h).lower()


# ----------------------------------------------------------------- local sendmail fixture
@pytest.fixture()
def fake_sendmail(tmp_path):
    log = tmp_path / "argv.log"
    script = tmp_path / "sendmail"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys
        data = sys.stdin.buffer.read()
        open({str(log)!r}, "a").write(repr(sys.argv[1:]) + "\\n" + str(len(data)) + "\\n")
        rcpt = sys.argv[-1]
        if rcpt.startswith("temp"): sys.exit(75)
        if rcpt.startswith("perm"): sys.exit(67)
        if rcpt.startswith("slow"):
            import time; time.sleep(5)
        sys.exit(0)
        """))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def _msg(to):
    return build_message(sender_name=None, sender_address="n@example.test", reply_to=None, to=to,
                         message_id="<m@example.test>", mail=RenderedMail("S", "<p/>", "t"), unsubscribe_url=None)


def test_sendmail_fixed_argv_no_shell(fake_sendmail):
    script, log = fake_sendmail
    t = SendmailTransport(path=str(script), timeout=3)
    assert t.argv("n@example.test", "a@example.test") == [str(script), "-i", "-f", "n@example.test", "--", "a@example.test"]
    assert t.send(_msg("a@example.test"), "n@example.test", "a@example.test").outcome == ACCEPTED
    line = log.read_text().splitlines()[0]
    assert "'--', 'a@example.test'" in line


def test_sendmail_exit_codes_and_timeout(fake_sendmail):
    script, _ = fake_sendmail
    t = SendmailTransport(path=str(script), timeout=1)
    assert t.send(_msg("temp@example.test"), "n@example.test", "temp@example.test").outcome == TEMPORARY
    assert t.send(_msg("perm@example.test"), "n@example.test", "perm@example.test").outcome == PERMANENT
    assert t.send(_msg("slow@example.test"), "n@example.test", "slow@example.test").outcome == UNKNOWN


def test_sendmail_rejects_relative_path_and_option_like_rcpt():
    assert SendmailTransport(path="sendmail").send(_msg("a@example.test"), "n@example.test", "a@example.test").outcome == PERMANENT
    assert SendmailTransport(path="/bin/true").send(_msg("a@example.test"), "n@example.test", "-oQ").outcome == PERMANENT


# ----------------------------------------------------------------- sendmail readiness / allowlist
from makenna.mail import sendmail_check as smc  # noqa: E402


def test_sendmail_allowlist():
    assert smc.is_allowed("/usr/sbin/sendmail", None)
    assert smc.is_allowed("/opt/mta/bin/sendmail", "/opt/mta/bin/sendmail")
    for bad in ("/bin/sh", "/usr/sbin/../../bin/sh", "sendmail", "", None, "/usr/sbin//sendmail"):
        assert not smc.is_allowed(bad, "/opt/mta/bin/sendmail")


def test_sendmail_check_missing_binary(tmp_path):
    p = str(tmp_path / "sendmail")
    r = smc.check_sendmail(p, p)
    assert r.allowed and not r.exists and not r.ready and "설치" in r.problems[0]


def test_sendmail_check_ready_and_bad_perms(tmp_path):
    p = tmp_path / "sendmail"
    p.write_text("#!/bin/sh\nexit 0\n")
    os.chmod(p, 0o755)
    r = smc.check_sendmail(str(p), str(p))
    assert r.ready and r.executable and r.regular_file, r.problems
    os.chmod(p, 0o775)
    assert "쓰기" in " ".join(smc.check_sendmail(str(p), str(p)).problems)
    os.chmod(p, 0o644)
    assert not smc.check_sendmail(str(p), str(p)).executable


def test_sendmail_check_never_executes(tmp_path):
    marker = tmp_path / "ran"
    p = tmp_path / "sendmail"
    p.write_text(f"#!/bin/sh\ntouch {marker}\n")
    os.chmod(p, 0o755)
    smc.check_sendmail(str(p), str(p))
    assert not marker.exists()


def test_build_transport_refuses_unlisted_sendmail(session, monkeypatch):
    monkeypatch.setenv("MAIL_ENABLED", "true")
    monkeypatch.delenv("SENDMAIL_PATH", raising=False)
    m = ob.mail_settings(session)
    m.enabled, m.transport, m.sendmail_path = True, "sendmail", "/bin/sh"
    with pytest.raises(RealMailNotAllowed, match="allowlist"):
        build_transport(m, Settings.from_env(), campaign_approved=True)
