"""Run the logged-in admin E2E against throwaway services.

    .venv/bin/python -I scripts/run_e2e.py [--out DIR] [--chromium PATH]

Creates (all temporary, removed afterwards): a SQLite DB migrated to head with FICTIONAL
FIXTURE lifecycle rows (example.test evidence URLs, not real EOS dates), a users file with a
random one-off admin password, random session/unsubscribe secrets. Starts uvicorn and
`next start` (after building with MAKENNA_API_ORIGIN pointing at the temp API), runs
scripts/e2e_admin.mjs, then stops everything. Mail stays on the mock transport.
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float = 60) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"timeout waiting for {url}")


def seed(db_url: str) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from makenna.db.models import Product
    from makenna.lifecycle.history import Observation, record_observation

    engine = create_engine(db_url)
    today = date.today()
    with Session(engine) as s:
        s.add(Product(slug="fixture-os", name="FIXTURE OS (DEMO)", category="os", enabled=True))
        s.flush()
        for branch, end in (("1", date(today.year - 2, 3, 31)), ("2", date(today.year + 2, 1, 31)), ("3", None)):
            record_observation(s, Observation("fixture-os", branch, "general", end,
                                              "official" if end else "unknown", "actual" if end else "unknown",
                                              evidence_url="https://vendor.example.test/lifecycle" if end else None),
                               today=today)
        s.commit()
    engine.dispose()


def main() -> int:
    from makenna.auth_file import hash_password
    from visual_compare import find_chromium

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--chromium")
    a = ap.parse_args()
    chrome = find_chromium(a.chromium)
    work = Path(tempfile.mkdtemp(prefix="mck-e2e-"))
    out = Path(a.out) if a.out else work / "out"
    out.mkdir(parents=True, exist_ok=True)
    api_port, web_port = free_port(), free_port()
    db_url = f"sqlite:///{work / 'e2e.db'}"
    # first-login flow: temporary password flagged must_change, then changed in the UI
    user, pw, new_pw = "e2e.admin", secrets.token_urlsafe(6), "E2e-" + secrets.token_urlsafe(18)
    users = work / "users"
    users.write_text(f"{user}:admin:{hash_password(pw, initial=True)}:must_change\n")
    users.chmod(0o600)
    env = {**os.environ, "DATABASE_URL": db_url, "MAKENNA_USERS_FILE": str(users),
           "MAKENNA_SESSION_SECRET": secrets.token_hex(32), "MAIL_UNSUBSCRIBE_SECRET": secrets.token_hex(32),
           "MAKENNA_COOKIE_SECURE": "false", "MAIL_ENABLED": "false", "MAIL_TRANSPORT": "mock",
           "MAKENNA_CHROMIUM": str(chrome)}  # real PDF render: A4 check + one-page publish
    procs: list[subprocess.Popen] = []
    try:
        subprocess.run([str(ROOT / ".venv/bin/alembic"), "upgrade", "head"], cwd=ROOT, env=env, check=True,
                       capture_output=True)
        seed(db_url)
        procs.append(subprocess.Popen([str(ROOT / ".venv/bin/uvicorn"), "makenna.api.app:create_app", "--factory",
                                       "--app-dir", "backend", "--host", "127.0.0.1", "--port", str(api_port)],
                                      cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        wait_http(f"http://127.0.0.1:{api_port}/healthz")
        fenv = {**os.environ, "MAKENNA_API_ORIGIN": f"http://127.0.0.1:{api_port}"}
        subprocess.run(["npx", "next", "build"], cwd=ROOT / "frontend", env=fenv, check=True, capture_output=True)
        procs.append(subprocess.Popen(["npx", "next", "start", "-H", "127.0.0.1", "-p", str(web_port)],
                                      cwd=ROOT / "frontend", env=fenv, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, start_new_session=True))
        wait_http(f"http://127.0.0.1:{web_port}/login")
        r = subprocess.run(["node", str(ROOT / "scripts/e2e_admin.mjs")], cwd=ROOT,
                           env={**os.environ, "E2E_APP": f"http://127.0.0.1:{web_port}", "E2E_CHROME": chrome,
                                "E2E_USER": user, "E2E_PASS": pw, "E2E_NEWPASS": new_pw,
                                "E2E_OUT": str(out)}, timeout=300)
        print(f"screenshots/results: {out}")
        return r.returncode
    finally:
        for p in procs:
            try:
                os.killpg(p.pid, 15) if p.args[0] == "npx" else p.terminate()
            except Exception:
                p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        for f in (users, work / "e2e.db"):
            f.unlink(missing_ok=True)
        if a.out:  # keep only the requested output dir; remove the temp work dir itself
            shutil.rmtree(work, ignore_errors=True)
        else:
            print("no --out given: screenshots were removed with the temp dir")
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
