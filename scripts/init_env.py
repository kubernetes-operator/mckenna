"""Create / check the local `.env` for Makenna (run by the operator, not by an AI agent).

    .venv/bin/python -I scripts/init_env.py                 # create .env (SQLite, mail OFF)
    .venv/bin/python -I scripts/init_env.py --postgres      # create .env for deploy/docker-compose
    .venv/bin/python -I scripts/init_env.py --check         # validate an existing .env (names only)
    .venv/bin/python -I scripts/init_env.py --template      # print the template without secret values

- Secrets (session, unsubscribe, local Postgres password) are generated with `secrets` and written
  straight into the file (mode 600). They are never printed; output lists variable NAMES only.
- Never overwrites an existing file. Never creates accounts: the first admin is created with
  `python -m makenna.auth_file init-admin <MAKENNA_USERS_FILE>` (password typed on the TTY).
- Mail stays OFF with the mock transport. Sendmail can be switched on later (docs/11).
"""
from __future__ import annotations

import argparse
import os
import secrets
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_KEYS = {"MAKENNA_SESSION_SECRET", "MAIL_UNSUBSCRIBE_SECRET", "POSTGRES_PASSWORD"}
MIN_SECRET_HEX = 64  # 32 bytes

# (key, default, comment). "<secret>" is replaced by a fresh random value; "<root>" by the repo path.
TEMPLATE: list[tuple[str, str, str]] = [
    ("# --- 기본", "", ""),
    ("TZ", "Asia/Seoul", ""),
    ("DATABASE_URL", "sqlite:///<root>/var/makenna.db", "개발 기본 SQLite. --postgres 이면 compose의 PostgreSQL"),
    ("REDIS_URL", "", "작업 큐 연결 전까지 비워 둠"),
    ("AUTO_PUBLISH", "false", "자동 공개 발행 금지(AGENTS.md)"),
    ("EOS_HISTORY_YEARS", "5", ""),
    ("MAKENNA_LIFECYCLE_SOURCES", "kubernetes,rocky",
     "EOS 공식 출처. 약관 확인 완료: kubernetes,rocky. ubuntu·rhel·windows-server는 법무 확인 후 직접 추가(docs/13)"),
    ("MAKENNA_OBJECT_DIR", "<root>/var/objects", "로고·공식 페이지 원본 보관 위치(S3 연결 전)"),
    ("# --- 로그인 (docs/10-file-login.md)", "", ""),
    ("MAKENNA_USERS_FILE", "<root>/secrets/users", "계정 파일. init-admin 명령으로 생성"),
    ("MAKENNA_SESSION_SECRET", "<secret>", "세션 서명 키(32바이트 이상). 바꾸면 전원 로그아웃"),
    ("MAKENNA_SESSION_TTL_SECONDS", "28800", "8시간"),
    ("MAKENNA_COOKIE_SECURE", "false", "로컬 http 전용 false. https 운영에서는 반드시 true"),
    ("MAKENNA_TRUSTED_PROXIES", "", "앞단 프록시가 X-Forwarded-For를 덮어쓸 때만 그 주소(CIDR)"),
    ("MAKENNA_API_RATE_PER_MINUTE", "600", "IP당 분당 API 요청 한도. 0=끔"),
    ("# --- 웹 (next build 시점에 고정)", "", ""),
    ("MAKENNA_API_ORIGIN", "http://127.0.0.1:8000", ""),
    ("# --- 메일: 기본 OFF + 모의 발송 (docs/11-sendmail-integration.md)", "", ""),
    ("MAIL_ENABLED", "false", ""),
    ("MAIL_AUTO_SEND", "false", ""),
    ("MAIL_TRANSPORT", "mock", "mock | sendmail | smtp_relay. sendmail 설치·검사 후 변경"),
    ("SENDMAIL_PATH", "/usr/sbin/sendmail", "허용 목록에 있는 경로만 사용 가능"),
    ("MAIL_FROM", "", "발신 주소(결정 후 입력)"),
    ("MAIL_REPLY_TO", "", ""),
    ("MAIL_UNSUBSCRIBE_SECRET", "<secret>", "수신 거부 링크 서명 키"),
    ("MAKENNA_ALLOW_REAL_MAIL", "false", "실제 발송 최종 안전장치. 승인 전 false 유지"),
    ("SMTP_HOST", "", "smtp_relay 사용 시에만"),
    ("SMTP_PORT", "587", ""),
    ("SMTP_TLS_MODE", "starttls", ""),
    ("SMTP_USERNAME", "", "사용자가 직접 입력"),
    ("SMTP_PASSWORD", "", "사용자가 직접 입력"),
    ("# --- 기타", "", ""),
    ("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE", "false", "DB 다운그레이드 안전장치"),
    ("MAKENNA_CHROMIUM", "", "PDF 한 장 검사용 Chromium 경로(비우면 자동 탐색)"),
    ("LLM_PROVIDER", "mock", ""),
    ("LLM_API_KEY", "", "사용자가 직접 입력"),
]


def render(postgres: bool, with_secrets: bool) -> str:
    lines = ["# Makenna .env — scripts/init_env.py 로 생성. 저장소에 커밋하지 않는다(.gitignore).", ""]
    pg_pw = secrets.token_hex(24) if with_secrets else ""
    for key, default, comment in TEMPLATE:
        if key.startswith("#"):
            lines += ["", key]
            continue
        value = default.replace("<root>", str(ROOT))
        if key == "DATABASE_URL" and postgres:
            value = f"postgresql+psycopg://makenna:{pg_pw}@127.0.0.1:5432/makenna" if with_secrets else ""
            comment = "deploy/docker-compose 의 PostgreSQL"
        if value == "<secret>":
            value = secrets.token_hex(32) if with_secrets else ""
        if comment:
            lines.append(f"# {comment}")
        lines.append(f"{key}={value}")
    if postgres:
        lines += ["", "# --- deploy/docker-compose (docker compose --env-file ../../.env up -d)",
                  f"POSTGRES_PASSWORD={pg_pw}", "POSTGRES_PORT=5432", "REDIS_PORT=6379"]
    return "\n".join(lines) + "\n"


def parse_env(text: str) -> dict[str, str]:
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def check(path: Path) -> int:
    problems: list[str] = []
    if not path.exists():
        print(f"{path} 없음 → scripts/init_env.py 로 생성하세요.")
        return 1
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        problems.append(f"{path.name}: 권한이 너무 넓음 → chmod 600 {path}")
    env = parse_env(path.read_text(encoding="utf-8"))
    required = [k for k, _, _ in TEMPLATE if not k.startswith("#")]
    for k in required:
        if k not in env:
            problems.append(f"{k}: 없음")
    for k in ("MAKENNA_SESSION_SECRET", "MAIL_UNSUBSCRIBE_SECRET"):
        if len(env.get(k, "").encode()) < 32:
            problems.append(f"{k}: 32바이트 이상 필요")
    if env.get("MAIL_ENABLED", "false").lower() in {"1", "true", "yes", "on"}:
        problems.append("MAIL_ENABLED=true: 실제 발송 승인 전이면 false로 두세요(경고)")
    users = env.get("MAKENNA_USERS_FILE", "")
    if users:
        up = Path(users)
        if not up.exists():
            problems.append(f"MAKENNA_USERS_FILE: 파일 없음 → PYTHONPATH=backend .venv/bin/python -m makenna.auth_file init-admin {up}")
        elif up.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            problems.append(f"MAKENNA_USERS_FILE: 그룹/기타 쓰기 권한 → chmod 600 {up}")
        elif not os.access(up.parent, os.W_OK):
            problems.append("MAKENNA_USERS_FILE: API 프로세스가 디렉터리에 쓸 수 없으면 비밀번호 변경이 실패합니다(경고)")
    for p in problems:
        print(f"- {p}")
    print("이상 없음" if not problems else f"{len(problems)}건 확인 필요")
    return 1 if any("경고" not in p for p in problems) else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / ".env"))
    ap.add_argument("--postgres", action="store_true", help="DATABASE_URL/POSTGRES_PASSWORD for deploy/docker-compose")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true")
    g.add_argument("--template", action="store_true", help="print the template with empty secrets")
    a = ap.parse_args()
    out = Path(a.out)
    if a.template:
        sys.stdout.write(render(a.postgres, with_secrets=False))
        return 0
    if a.check:
        return check(out)
    if out.exists():
        print(f"{out} 이(가) 이미 있습니다. 덮어쓰지 않습니다(--check 로 점검).", file=sys.stderr)
        return 2
    content = render(a.postgres, with_secrets=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(content)
    env = parse_env(content)
    for d in (Path(env["MAKENNA_USERS_FILE"]).parent, ROOT / "var"):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
    print(f"생성: {out} (권한 600)")
    print("무작위로 생성된 비밀값(값은 출력하지 않음): " + ", ".join(sorted(k for k in env if k in SECRET_KEYS)))
    print("다음 단계:")
    print(f"  PYTHONPATH=backend .venv/bin/python -m makenna.auth_file init-admin {env['MAKENNA_USERS_FILE']}")
    print("  scripts/run_local.sh migrate && scripts/run_local.sh api   # 다른 터미널: scripts/run_local.sh web")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
