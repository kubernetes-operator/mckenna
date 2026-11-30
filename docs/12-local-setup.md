# 처음 실행하기 (환경 변수 · 최초 관리자)

2026-11-29 사용자 요청: 환경 변수는 기본 구성으로 자동 생성하고, 최초 관리자 `admin`은
운영자가 정한 임시 비밀번호(예: `password`)로 첫 로그인 후 바로 변경한다. 다른 계정은 운영자가 나중에 직접 추가한다.

> 비밀값과 비밀번호는 **운영자가 아래 명령을 직접 실행해서** 만든다. 에이전트는 조직 규칙상
> 자격 증명을 만들거나 `.env`를 편집하지 않는다. 스크립트는 값을 화면에 출력하지 않는다.

## 1. `.env` 만들기 (한 번)
```bash
cd /ai/mckenna
.venv/bin/python -I scripts/init_env.py            # SQLite로 시작 (가장 간단)
# 또는 PostgreSQL(deploy/docker-compose) 사용:
# .venv/bin/python -I scripts/init_env.py --postgres
```
- `/ai/mckenna/.env`(권한 600)를 만들고 세션 키·수신 거부 링크 키(·로컬 DB 비밀번호)를 무작위로 채운다.
- 이미 있으면 덮어쓰지 않는다. 점검: `scripts/run_local.sh check` (변수 이름만 출력)
- 템플릿만 보기: `.venv/bin/python -I scripts/init_env.py --template`
- `.env`는 `.gitignore` 대상이라 커밋되지 않는다.

기본값 요약
| 구분 | 기본값 | 바꿀 때 |
|---|---|---|
| DB | `sqlite:///<repo>/var/makenna.db` | `--postgres` 로 생성하거나 `DATABASE_URL` 수정 |
| 계정 파일 | `<repo>/secrets/users` | `MAKENNA_USERS_FILE` |
| 쿠키 Secure | `false` (로컬 http) | **https 운영에서는 `true`** |
| 프록시 신뢰 | 비어 있음 | 앞단 프록시가 X-Forwarded-For를 덮어쓸 때만 (docs/10) |
| 메일 | `MAIL_ENABLED=false`, `MAIL_TRANSPORT=mock`, `MAKENNA_ALLOW_REAL_MAIL=false` | Sendmail 설치 후 docs/11 절차 |
| 자동 공개 | `AUTO_PUBLISH=false` | 변경하지 않음 |

## 2. 최초 관리자 만들기 (한 번)
```bash
PYTHONPATH=backend .venv/bin/python -m makenna.auth_file init-admin /ai/mckenna/secrets/users
# initial password for admin ...: password   ← 직접 입력(화면에 표시되지 않음), 8자 이상
```
- `admin` / 역할 `admin` / **최초 로그인 시 변경 필수** 표시로 파일을 새로 만든다(권한 600, 기존 파일은 덮어쓰지 않음).
- 첫 로그인하면 비밀번호 변경 화면으로 이동하며, 바꾸기 전에는 다른 관리자 메뉴와 API가 모두 막힌다(서버에서 403).
- 새 비밀번호: 8자 이상(2026-11-30 사용자 결정, 이전 12자), 현재와 다름, 아이디·흔한 단어(`password` 등)·같은 문자 반복 불가.
- 변경하면 계정 파일이 원자적으로 다시 쓰이고(주석·다른 계정 유지), 다른 곳의 기존 로그인은 모두 끊긴다.
- API 프로세스가 계정 파일이 있는 **디렉터리에 쓰기 권한**이 있어야 한다(없으면 503 안내).

## 3. 실행
```bash
scripts/run_local.sh migrate
scripts/run_local.sh api          # http://127.0.0.1:8000
scripts/run_local.sh web          # 다른 터미널, http://127.0.0.1:3000 → /login
```
PostgreSQL을 쓰는 경우 먼저:
```bash
cd deploy/docker-compose && docker compose --env-file ../../.env up -d --wait
```

## 4. 나중에 할 일
- 계정 추가: `PYTHONPATH=backend .venv/bin/python -m makenna.auth_file hash <아이디> <역할> [--must-change] >> secrets/users` (docs/10)
- Sendmail 설치 후: 관리자 > 메일 발송 > sendmail 검사 → docs/11의 단계대로 `MAIL_TRANSPORT=sendmail` 전환. 실제 발송은 별도 승인 후.
- https 운영: `MAKENNA_COOKIE_SECURE=true`, 앞단 프록시 구성에 맞게 `MAKENNA_TRUSTED_PROXIES`.
