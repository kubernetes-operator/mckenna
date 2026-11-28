"""Mockup vs. implementation screenshot comparison (docs/06: "UI는 승인 목업과 시각 비교한다").

Usage:
    .venv/bin/python -I scripts/visual_compare.py --app http://127.0.0.1:3000 --out <dir> [--chromium PATH]

- Never modifies the mockup: a temporary copy gets a tiny script appended that calls the mockup's
  own go()/admin toggle to open a given menu, then headless Chromium screenshots both.
- Demo data and real data differ, so only the shared chrome is compared pixel-wise:
  header bar, and (admin) the sidebar column. The mockup's "UI PROTOTYPE" banner is excluded.
- Writes side-by-side PNGs and a JSON report with the % of differing pixels per region.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
MOCKUP = ROOT / "mockups" / "playce-tech-intelligence-v0.3.html"
W, H = 1440, 900
HEADER_H = 70  # mockup header height at 1440px (18px padding + brand block)

PAGES = [  # (name, mockup JS, app path, admin)
    ("home", "go('Home')", "/", False),
    ("lifecycle", "go('Lifecycle')", "/lifecycle", False),
    ("admin-lifecycle", "admin=true;go('Lifecycle')", "/admin/lifecycle", True),
    ("admin-branding", "admin=true;go('Branding')", "/admin/branding", True),
    ("admin-mail", "admin=true;go('Mail')", "/admin/mail", True),
]


def find_chromium(explicit: str | None) -> str:
    if explicit:
        return explicit
    for pat in ("~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
                "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome"):
        hits = sorted(glob.glob(os.path.expanduser(pat)))
        if hits:
            return hits[-1]
    found = shutil.which("chromium") or shutil.which("google-chrome")
    if not found:
        sys.exit("no Chromium found (use --chromium)")
    return found


def shot(chrome: str, url: str, out: Path) -> Image.Image:
    subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    f"--window-size={W},{H}", "--virtual-time-budget=4000", f"--screenshot={out}", url],
                   check=True, capture_output=True, timeout=120)
    return Image.open(out).convert("RGB")


def diff_pct(a: Image.Image, b: Image.Image) -> float:
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 24 else 0)
    changed = a.width * a.height - d.histogram()[0]
    return round(100 * changed / (a.width * a.height), 2)


def find_band_top(img: Image.Image, x: int, start: int) -> int:
    """First row at/after `start` where column x leaves the header/banner background."""
    px = img.load()
    for y in range(start, img.height):
        if px[x, y] == (255, 255, 255):
            return y
    return start


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--chromium")
    a = ap.parse_args()
    chrome = find_chromium(a.chromium)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mock_html = MOCKUP.read_text(encoding="utf-8")
    report = {}
    with tempfile.TemporaryDirectory() as td:
        for name, js, path, admin in PAGES:
            copy = Path(td) / f"{name}.html"
            copy.write_text(mock_html.replace("</body>", f"<script>{js}</script></body>"), encoding="utf-8")
            m = shot(chrome, copy.as_uri(), out / f"{name}-mockup.png")
            r = shot(chrome, a.app.rstrip("/") + path, out / f"{name}-app.png")
            regions = {"header": diff_pct(m.crop((0, 0, W, HEADER_H)), r.crop((0, 0, W, HEADER_H)))}
            if admin:
                # sidebar starts below header (+ banner in the mockup); align each by its own top
                mt = find_band_top(m, 100, HEADER_H + 20)
                rt = find_band_top(r, 100, HEADER_H - 5)
                hgt = 420
                regions["sidebar"] = diff_pct(m.crop((0, mt, 205, mt + hgt)), r.crop((0, rt, 205, rt + hgt)))
            side = Image.new("RGB", (W * 2 + 20, H), "white")
            side.paste(m, (0, 0))
            side.paste(r, (W + 20, 0))
            side.save(out / f"{name}-side-by-side.png")
            report[name] = regions
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
