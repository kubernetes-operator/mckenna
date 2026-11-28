"""Branding in publication HTML / mail (docs/08 검증 기준: 없음·단독·동시·삭제·과거 불변·HTML/email 일치)."""
import hashlib

import pytest

from makenna import branding as b
from makenna import publishing as pb
from makenna.mail.message import build_message
from tests.unit.test_branding import img_bytes

C = pb.IssueContent(kind="weekly", issue_label="ISSUE #024 · DEMO", title="Infrastructure <Weekly>",
                    date_label="2026.11.29", body_html="<h2>01 / 요약</h2><p>DEMO 본문</p>", body_text="DEMO 본문",
                    public_url="https://portal.example.test/w/24")


@pytest.fixture()
def store():
    return b.InMemoryObjectStore()


def publish(session, make_publication, slug):
    pub = make_publication(slug)
    b.pin_branding_to_publication(session, pub)
    session.add(pub)
    session.flush()
    return pub


def test_no_branding_html_and_mail_have_no_company_block(session, store):
    html = pb.render_issue_html(C, None, css="")
    assert '<div class="paper"><div class="row"><div class="eyebrow">PLAYCE TECH WEEKLY</div>' in html
    assert "회사 로고" not in html and "<strong>" not in html
    m = pb.render_issue_mail(C, None, store)
    assert m.logo_png is None and "회사 로고" not in m.html
    assert m.text.splitlines()[0].startswith("PLAYCE TECH WEEKLY")


def test_escaping_and_trusted_body(session, store):
    html = pb.render_issue_html(C, None, css="")
    assert "Infrastructure &lt;Weekly&gt;" in html and "<h2>01 / 요약</h2>" in html
    assert "Infrastructure &lt;Weekly&gt;" in pb.render_issue_mail(C, None, store).html


def test_name_only(session, store):
    rev = b.update_branding(session, store, "admin", company_name="예시 주식회사")
    html = pb.render_issue_html(C, rev, css="")
    assert "<strong>예시 주식회사</strong>" in html and "<img" not in html
    m = pb.render_issue_mail(C, rev, store)
    assert "예시 주식회사" in m.html and m.text.splitlines()[0] == "예시 주식회사" and m.logo_png is None


def test_logo_only_cid_matches_pinned_hash(session, store):
    rev = b.update_branding(session, store, "admin", logo_bytes=img_bytes())
    m = pb.render_issue_mail(C, rev, store, logo_mode="cid")
    assert 'src="cid:brand-logo"' in m.html and hashlib.sha256(m.logo_png).hexdigest() == rev.logo_sha256
    msg = build_message(sender_name="T", sender_address="n@example.test", reply_to=None, to="a@example.test",
                        message_id="<x@example.test>", mail=m, unsubscribe_url=None)
    parts = [p for p in msg.walk() if p.get("Content-ID") == "<brand-logo>"]
    assert len(parts) == 1 and parts[0].get_content_type() == "image/png"


def test_logo_modes_url_and_none(session, store):
    rev = b.update_branding(session, store, "admin", logo_bytes=img_bytes())
    assert "<img" not in pb.render_issue_mail(C, rev, store, logo_mode="none").html
    assert "<img" not in pb.render_issue_mail(C, rev, store, logo_mode="url", logo_public_url="http://x.test/l.png").html
    m = pb.render_issue_mail(C, rev, store, logo_mode="url", logo_public_url="https://cdn.example.test/l.png")
    assert 'src="https://cdn.example.test/l.png"' in m.html and m.logo_png is None


def test_tampered_logo_object_is_rejected(session, store):
    rev = b.update_branding(session, store, "admin", logo_bytes=img_bytes())
    store.put(rev.logo_object_key, img_bytes(color=(200, 0, 0)), "image/png")
    with pytest.raises(ValueError, match="hash"):
        pb.render_issue_mail(C, rev, store)


def test_past_issue_keeps_branding_at_publish_time(session, store, make_publication):
    b.update_branding(session, store, "admin", company_name="OLD Co")
    old = publish(session, make_publication, "w47")
    b.update_branding(session, store, "admin", company_name="NEW Co")
    new = publish(session, make_publication, "w48")
    b.update_branding(session, store, "admin", company_name=None, logo_bytes=None)  # cleared afterwards
    none = publish(session, make_publication, "w49")
    assert "OLD Co" in pb.render_issue_html(C, pb.pinned_revision(session, old), css="")
    assert "NEW Co" in pb.render_issue_mail(C, pb.pinned_revision(session, new), store).html
    assert pb.pinned_revision(session, none) is None
    assert pb.render_issue_html(C, pb.pinned_revision(session, none), css="") == pb.render_issue_html(C, None, css="")


def test_html_and_mail_show_same_branding(session, store):
    rev = b.update_branding(session, store, "admin", company_name="ACME", logo_bytes=img_bytes())
    html = pb.render_issue_html(C, rev, logo_src=f"/api/v1/public/branding/{rev.logo_sha256}.png", css="")
    m = pb.render_issue_mail(C, rev, store)
    for out in (html, m.html):
        assert "ACME" in out and "회사 로고" in out and out.index("회사 로고") < out.index("PLAYCE TECH WEEKLY")


def test_security_kind_and_insecure_public_url(session, store):
    c = pb.IssueContent("security", "ALERT #013", "보안 권고", "2026.11.29", "<p>x</p>", "x", public_url="javascript:alert(1)")
    m = pb.render_issue_mail(c, None, store)
    assert m.subject.startswith("[보안 권고]") and "PLAYCE SECURITY ALERT" in m.html
    assert "javascript:" not in m.html and "javascript:" not in m.text


def test_html_uses_mockup_css(session):
    assert ".paper{" in pb.render_issue_html(C, None)
