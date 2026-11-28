import io

import pytest
from PIL import Image

from makenna import branding as b
from makenna.db.models import BrandingRevision


def img_bytes(fmt="PNG", size=(120, 40), color=(10, 20, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture()
def store():
    return b.InMemoryObjectStore()


def test_no_branding_keeps_v02_header(session):
    assert b.current_revision(session) is None
    assert b.header_context(None) is None
    assert b.render_brand_block_html(None) == ""


def test_company_name_only(session, store):
    rev = b.update_branding(session, store, "admin", company_name="  예시 주식회사 ")
    ctx = b.header_context(rev)
    assert ctx["company_name"] == "예시 주식회사" and ctx["logo_src"] is None
    assert "<img" not in b.render_brand_block_html(ctx)


def test_logo_only(session, store):
    rev = b.update_branding(session, store, "admin", logo_bytes=img_bytes("JPEG"))
    assert rev.company_name is None and rev.logo_object_key.startswith("branding/logo/")
    assert store.get(rev.logo_object_key).startswith(b"\x89PNG")  # re-encoded as PNG
    html = b.render_brand_block_html(b.header_context(rev, logo_src="cid:brand-logo"))
    assert "<img" in html and "<strong>" not in html


def test_both_and_escaping(session, store):
    rev = b.update_branding(session, store, "admin", company_name="<b>ACME</b>", logo_bytes=img_bytes("WEBP"))
    html = b.render_brand_block_html(b.header_context(rev, logo_src='x" onerror="y'))
    assert "&lt;b&gt;ACME&lt;/b&gt;" in html and 'onerror="y' not in html


def test_clearing_both_returns_to_v02(session, store):
    b.update_branding(session, store, "admin", company_name="ACME", logo_bytes=img_bytes())
    assert b.update_branding(session, store, "admin", company_name=None, logo_bytes=None) is None
    assert b.current_revision(session) is None


def test_unchanged_update_does_not_create_revision(session, store):
    r1 = b.update_branding(session, store, "admin", company_name="ACME")
    r2 = b.update_branding(session, store, "admin", company_name="ACME")
    assert r1.id == r2.id
    assert session.query(BrandingRevision).count() == 1


def test_past_publication_is_immutable_after_logo_delete(session, store, make_publication):
    rev1 = b.update_branding(session, store, "admin", company_name="ACME", logo_bytes=img_bytes())
    pub1 = make_publication("weekly-1")
    b.pin_branding_to_publication(session, pub1)
    session.add(pub1)
    session.flush()
    rev2 = b.update_branding(session, store, "admin", logo_bytes=None)  # delete logo
    pub2 = make_publication("weekly-2")
    b.pin_branding_to_publication(session, pub2)
    session.add(pub2)
    session.flush()
    assert pub1.branding_revision_id == rev1.id and pub2.branding_revision_id == rev2.id
    old = session.get(BrandingRevision, pub1.branding_revision_id)
    assert old.logo_object_key and store.get(old.logo_object_key)  # still renderable
    assert b.manifest_entry(old)["content_hash"] == rev1.content_hash
    with pytest.raises(b.BrandingError):
        b.pin_branding_to_publication(session, pub1)  # persisted snapshot cannot be re-pinned


def test_publication_without_branding_pins_null(session, store, make_publication):
    pub = make_publication()
    b.pin_branding_to_publication(session, pub)
    assert pub.branding_revision_id is None
    assert b.manifest_entry(None) == {"revision_id": None}


@pytest.mark.parametrize("payload,msg", [
    (b"", "빈"),
    (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "SVG"),
    (b"  <!DOCTYPE html><html></html>", "SVG/HTML"),
    (b"\x89PNG\r\n\x1a\n garbage", "해석"),
    (b"GIF89a" + b"\x00" * 50, "해석"),
])
def test_logo_rejected(payload, msg):
    with pytest.raises(b.BrandingError, match=msg):
        b.process_logo(payload)


def test_gif_rejected_even_if_decodable():
    with pytest.raises(b.BrandingError, match="PNG, JPEG, WebP"):
        b.process_logo(img_bytes("GIF"))


def test_logo_too_large():
    with pytest.raises(b.BrandingError, match="2MB"):
        b.process_logo(b"\x89PNG" + b"\x00" * (b.MAX_LOGO_BYTES + 1))


def test_logo_dimension_limit():
    with pytest.raises(b.BrandingError, match="크기"):
        b.process_logo(img_bytes("PNG", size=(5000, 10)))


def test_reencode_strips_appended_payload():
    data = img_bytes("PNG") + b"<script>alert(1)</script>"
    out = b.process_logo(data)
    assert b"<script>" not in out.png_bytes


@pytest.mark.parametrize("bad", ["A\nB", "A\rB", "A‮B", "x" * 121])
def test_company_name_rejected(bad):
    with pytest.raises(b.BrandingError):
        b.normalize_company_name(bad)
