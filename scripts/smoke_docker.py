"""Container smoke test: build the images, start the full stack under a throwaway compose project,
create a one-off admin, check login / forced password change / admin API, then remove everything.

    python3 -I scripts/smoke_docker.py [--port 38080] [--keep]

Uses a temporary env file with random throwaway secrets (never printed) and its own project name
(makenna-smoketest), so an existing deployment's containers and volumes are not touched.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import secrets
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_DIR = ROOT / "deploy" / "docker-compose"
PROJECT = "makenna-smoketest"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=38080)
    ap.add_argument("--keep", action="store_true", help="leave the stack running for manual checks")
    a = ap.parse_args()
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)

    with tempfile.TemporaryDirectory(prefix="makenna-smoke-") as tmp:
        env_file = Path(tmp) / "smoke.env"
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts/init_env.py"), "--docker", "--out", str(env_file)],
                       check=True, stdout=subprocess.DEVNULL)
        text = env_file.read_text()
        for k, v in {"MAKENNA_WEB_PORT": str(a.port), "MAKENNA_API_IMAGE": "makenna-api:smoketest",
                     "MAKENNA_WEB_IMAGE": "makenna-web:smoketest"}.items():
            text = "\n".join(f"{k}={v}" if line.startswith(f"{k}=") else line for line in text.splitlines()) + "\n"
        env_file.write_text(text)
        env = {**os.environ, "MAKENNA_ENV_FILE": str(env_file)}
        dc = ["docker", "compose", "--env-file", str(env_file), "-p", PROJECT, "-f", "compose.app.yaml"]

        def run(*args: str, **kw) -> subprocess.CompletedProcess:
            return subprocess.run([*dc, *args], cwd=COMPOSE_DIR, env=env, text=True, **kw)

        try:
            check("이미지 빌드", run("build", capture_output=True).returncode == 0)
            check("컨테이너 기동(healthy)", run("up", "-d", "--wait", capture_output=True).returncode == 0)
            pw = secrets.token_urlsafe(12)
            r = run("run", "-T", "--rm", "api", "python", "-m", "makenna.auth_file", "init-admin",
                    "/data/secrets/users", input=f"{pw}\n{pw}\n", capture_output=True)
            check("최초 관리자 생성(init-admin)", r.returncode == 0)

            base = f"http://localhost:{a.port}"
            class LocalhostSecure(http.cookiejar.DefaultCookiePolicy):
                # browsers treat http://localhost as a secure context; Python's cookiejar does not
                def return_ok_secure(self, cookie, request):
                    return True

            jar = http.cookiejar.CookieJar(policy=LocalhostSecure())
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

            def call(path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict | str]:
                req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                             headers={"Content-Type": "application/json", **(headers or {})})
                try:
                    with op.open(req, timeout=10) as resp:
                        raw = resp.read().decode()
                        return resp.status, (json.loads(raw) if raw.startswith("{") else raw)
                except urllib.error.HTTPError as e:
                    return e.code, ""

            check("로그인 화면", call("/login")[0] == 200)
            check("공개 EOS API", call("/api/v1/public/lifecycle")[0] == 200)
            code, body = call("/api/v1/auth/login", {"username": "admin", "password": pw})
            check("로그인 + 비밀번호 변경 필요 표시", code == 200 and isinstance(body, dict) and body.get("must_change") is True)
            check("변경 전 관리자 API 차단(403)", call("/api/v1/admin/lifecycle")[0] == 403)
            csrf = next((c.value for c in jar if c.name == "makenna_csrf"), "")
            new = secrets.token_urlsafe(18)
            code, _ = call("/api/v1/auth/password", {"current_password": pw, "new_password": new}, {"X-CSRF-Token": csrf})
            check("비밀번호 변경(계정 파일 쓰기)", code == 200)
            check("변경 후 관리자 API 사용", call("/api/v1/admin/lifecycle")[0] == 200)
        finally:
            if a.keep:
                print(f"--keep: {base} 에서 확인 후 정리: MAKENNA_ENV_FILE=... docker compose -p {PROJECT} -f compose.app.yaml down -v")
            else:
                run("down", "-v", capture_output=True)
                subprocess.run(["docker", "image", "rm", "makenna-api:smoketest", "makenna-web:smoketest"],
                               capture_output=True)
    ok = sum(1 for _, o, _ in results if o)
    print(f"{ok}/{len(results)} passed")
    return 0 if ok == len(results) and results else 1


if __name__ == "__main__":
    raise SystemExit(main())
