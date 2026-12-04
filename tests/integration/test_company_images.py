"""회사 이미지 (F09): upload validation, attach to a block, render in preview/publication, public exposure rules."""
import io

import pytest
from PIL import Image

from makenna.reports import images as ci
from tests.integration.test_pdf_one_page import CHROME
from tests.integration.test_reports import H, SUMMARY, blocks, c, create  # noqa: F401  (fixture)


def png(w=320, h=180, color=(30, 90, 160), fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, format=fmt)
    return out.getvalue()


def upload(c, data=None, title="아키텍처 그림", credit="자체 제작 (FIXTURE)", name="a.png"):
    return c.post("/api/v1/admin/company-images", headers=H["editor"],
                  files={"file": (name, data if data is not None else png(), "image/png")},
                  data={"title": title, "credit": credit})


def test_process_rejects_bad_files_and_reencodes():
    for bad in (b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"GIF89a....", b"\x89PNG\r\n\x1a\nbroken"):
        with pytest.raises(ci.ImageError):
            ci.process(bad)
    big = ci.process(png(3200, 400))
    assert big.width == ci.OUT_MAX_W and big.height == 200 and big.mime == "image/png"
    assert ci.process(png(fmt="JPEG")).mime == "image/png"  # re-encoded, metadata dropped
    with pytest.raises(ci.ImageError):
        ci.process(b"\0" * (ci.MAX_BYTES + 1))


def test_upload_requires_name_and_credit(c):
    assert upload(c, credit="  ").status_code == 422
    assert upload(c, title="").status_code == 422
    assert upload(c, data=b"<html>x</html>").status_code == 422
    assert c.post("/api/v1/admin/company-images", files={"file": ("a.png", png(), "image/png")},
                  data={"title": "x", "credit": "y"}).status_code in (401, 403)  # login required
    r = upload(c)
    assert r.status_code == 201, r.text
    img = r.json()
    assert img["width"] == 320 and img["credit"] == "자체 제작 (FIXTURE)"
    assert upload(c).json()["sha256"] == img["sha256"]  # same bytes -> same library entry
    lst = c.get("/api/v1/admin/company-images", headers=H["editor"]).json()
    assert [x["sha256"] for x in lst["items"]] == [img["sha256"]]
    got = c.get(f"/api/v1/admin/company-images/{img['sha256']}", headers=H["editor"])
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert c.get(f"/api/v1/admin/company-images/{img['sha256']}").status_code in (401, 403)


def test_attach_render_publish_and_public_rules(c):
    sha = upload(c).json()["sha256"]
    rep = create(c)
    rid = rep["id"]
    bad = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "image": {"sha256": "0" * 64}}]}})
    assert bad.status_code == 422
    bad = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "image": {"sha256": sha, "size": "xl"}}]}})
    assert bad.status_code == 422
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [
            {"key": "topic", "title": "FIXTURE 토픽", "summary": SUMMARY,
             "image": {"sha256": sha, "size": "m", "caption": "<b>클러스터 구성</b>"}}]}})
    assert rep.status_code == 200, rep.text
    img = blocks(rep.json())["topic"]["image"]
    assert img == {"sha256": sha, "title": "아키텍처 그림", "credit": "자체 제작 (FIXTURE)", "width": 320, "height": 180,
                   "size": "m", "caption": "<b>클러스터 구성</b>"}
    prev = c.get(f"/api/v1/admin/reports/{rid}/preview.html", headers=H["editor"]).text
    assert 'src="data:image/png;base64,' in prev and "max-width:70%;max-height:150px" in prev
    assert "&lt;b&gt;클러스터 구성&lt;/b&gt; · 출처: 자체 제작 (FIXTURE)" in prev
    # drafts never expose the picture publicly
    assert c.get(f"/api/v1/public/images/{sha}").status_code == 404
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2})
    assert c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2}).status_code == 200
    html = c.get("/api/v1/public/reports/weekly-2099-w11/html").text
    assert 'src="data:image/png;base64,' in html  # self-contained publication
    md = c.get("/api/v1/public/reports/weekly-2099-w11/md").text
    assert "_[이미지: 아키텍처 그림]" in md and "출처: 자체 제작 \\(FIXTURE\\)" in md
    pub = c.get(f"/api/v1/public/images/{sha}")
    assert pub.status_code == 200 and pub.headers["content-type"] == "image/png"
    assert blocks(c.get("/api/v1/public/reports/weekly-2099-w11").json())["topic"]["image"]["sha256"] == sha
    # removing the image is a normal edit; withdrawing the issue hides the picture again
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 2, "edits": {"blocks": [{"key": "topic", "image": None}]}}).json()
    assert "image" not in blocks(rep)["topic"]
    adm = c.get("/api/v1/admin/publications", headers=H["editor"]).json()["items"]
    c.post(f"/api/v1/admin/publications/{adm[0]['id']}/withdraw", headers=H["pub"])
    assert c.get(f"/api/v1/public/images/{sha}").status_code == 404
    assert c.get("/api/v1/public/images/not-a-sha").status_code == 422


def test_foot_block_cannot_hold_an_image(c):
    sha = upload(c).json()["sha256"]
    rid = create(c)["id"]
    r = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "foot", "image": {"sha256": sha}}]}})
    assert r.status_code == 200 and "image" not in blocks(r.json())["foot"]


@pytest.mark.skipif(not CHROME, reason="no Chromium available")
def test_publication_with_image_stays_one_a4_page(c, monkeypatch):
    monkeypatch.setenv("MAKENNA_CHROMIUM", CHROME)
    sha = upload(c, data=png(1600, 900)).json()["sha256"]
    rid = create(c)["id"]
    c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "title": "FIXTURE 토픽", "summary": SUMMARY,
                                                     "image": {"sha256": sha, "size": "l"}}]}})
    chk = c.post(f"/api/v1/admin/reports/{rid}/a4-check", headers=H["editor"]).json()
    assert chk == {"pages": 1, "ok": True, "revision_no": 2}
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2})
    r = c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2})
    assert r.status_code == 200, r.text
    assert r.json()["publications"][0]["pdf_pages"] == 1


def test_a4_check_without_chromium_reports_unknown(c):
    rid = create(c)["id"]
    assert c.post(f"/api/v1/admin/reports/{rid}/a4-check", headers=H["editor"]).json() == {
        "pages": None, "ok": None, "revision_no": 1}
