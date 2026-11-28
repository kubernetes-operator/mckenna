"""A4 one-page check with headless Chromium (docs/08). Skips when no Chromium is available.

Set MAKENNA_CHROMIUM to a chrome/chromium(-headless-shell) binary, or it is auto-detected from
the local Playwright cache. Content is DEMO-length text mirroring the mockup weekly paper.
"""
import glob
import os
import re
import shutil
import subprocess

import pytest

from makenna import branding as b
from makenna import publishing as pb
from tests.unit.test_branding import img_bytes


def _chromium():
    env = os.environ.get("MAKENNA_CHROMIUM")
    if env and os.access(env, os.X_OK):
        return env
    for pat in ("~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
                "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome"):
        hits = sorted(glob.glob(os.path.expanduser(pat)))
        if hits:
            return hits[-1]
    return shutil.which("chromium") or shutil.which("google-chrome")


CHROME = _chromium()
pytestmark = pytest.mark.skipif(not CHROME, reason="no Chromium available")

ROWS = "".join(f"<tr><td>DEMO 제품 {i}</td><td>1.x.{i}</td><td>1.x.{i + 1}</td><td>지원 중</td><td>예시</td></tr>"
               for i in range(8))
BODY = (
    "<h2>01 / 이번 주 요약</h2><p class=\"lead\">클라우드 인프라의 변화, 운영 안정성이 중심이 되다 (DEMO)</p>"
    "<p>신규 기술 도입 속도가 빨라질수록 검증된 버전과 보안 패치 관리가 중요해진다. DEMO 본문입니다.</p>"
    "<h2>02 / 버전 추적</h2><table><thead><tr><th>제품</th><th>이전</th><th>최신</th><th>상태</th><th>출처</th></tr>"
    f"</thead><tbody>{ROWS}</tbody></table>"
    "<h2>03 / 보안</h2><p>DEMO 보안 권고 요약 문단입니다. 실제 취약점이 아닙니다.</p>"
    "<h2>04 / 100자평</h2><p>DEMO 100자평 문단입니다.</p>"
    "<div class=\"foot\">출처: DEMO · 이 문서는 예시 데이터입니다.</div>"
)
C = pb.IssueContent("weekly", "ISSUE #024 · DEMO", "Infrastructure Weekly", "2026.11.29", BODY, "DEMO")


def pdf_pages(html: str, tmp_path) -> int:
    src, out = tmp_path / "issue.html", tmp_path / "issue.pdf"
    src.write_text(html, encoding="utf-8")
    subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", src.as_uri()], check=True, capture_output=True, timeout=120)
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    return len(re.findall(rb"/Type\s*/Page(?!s)", data))


@pytest.mark.parametrize("variant", ["none", "name", "logo", "both"])
def test_issue_fits_one_a4_page(session, tmp_path, variant):
    store = b.InMemoryObjectStore()
    rev, logo_src = None, None
    if variant != "none":
        rev = b.update_branding(session, store, "admin",
                                company_name="예시 주식회사" if variant in ("name", "both") else b._KEEP,
                                logo_bytes=img_bytes(size=(600, 200)) if variant in ("logo", "both") else b._KEEP)
        if rev.logo_object_key:
            (tmp_path / "logo.png").write_bytes(store.get(rev.logo_object_key))
            logo_src = "logo.png"
    assert pdf_pages(pb.render_issue_html(C, rev, logo_src=logo_src), tmp_path) == 1


def test_page_counter_detects_overflow(tmp_path):
    long = pb.IssueContent("weekly", "DEMO", "DEMO", "DEMO", BODY * 4, "DEMO")
    assert pdf_pages(pb.render_issue_html(long, None), tmp_path) > 1
