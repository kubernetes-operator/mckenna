#!/usr/bin/env bash
# Run Makenna locally with the variables from /ai/mckenna/.env (created by scripts/init_env.py).
#   scripts/run_local.sh migrate   # alembic upgrade head
#   scripts/run_local.sh api       # FastAPI on 127.0.0.1:8000
#   scripts/run_local.sh web       # next build + start on 127.0.0.1:3000
#   scripts/run_local.sh check     # validate .env and the users file (names only)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${MAKENNA_ENV_FILE:-$ROOT/.env}"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "$ENV_FILE 없음 → .venv/bin/python -I scripts/init_env.py 를 먼저 실행하세요." >&2
  exit 1
fi
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
cd "$ROOT"
case "${1:-}" in
  migrate) exec .venv/bin/alembic upgrade head ;;
  api) exec .venv/bin/uvicorn makenna.api.app:create_app --factory --app-dir backend \
         --host 127.0.0.1 --port "${MAKENNA_API_PORT:-8000}" ;;
  web)
    cd frontend
    npx next build
    exec npx next start -H 127.0.0.1 -p "${MAKENNA_WEB_PORT:-3000}" ;;
  check) exec .venv/bin/python -I scripts/init_env.py --check --out "$ENV_FILE" ;;
  *) sed -n '2,6p' "$0"; exit 2 ;;
esac
