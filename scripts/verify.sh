#!/usr/bin/env bash
# Makenna 전체 점검. 결과는 STATUS.md에 실제 실행한 것만 기록한다.
#   scripts/verify.sh            # 백엔드 pytest + 프론트 tsc/vitest
#   scripts/verify.sh --e2e      # + 로그인 후 브라우저 E2E (Chromium 필요, 임시 서비스)
#   scripts/verify.sh --docker   # + 컨테이너 빌드·기동 점검 (Docker 필요, 임시 프로젝트)
#   scripts/verify.sh --live     # + 실제 공식 EOS 사이트 파서 점검 (외부 읽기 접속)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
step() { printf '\n== %s\n' "$*"; }
step "backend: pytest"
.venv/bin/python -m pytest -q
step "frontend: tsc + vitest"
(cd frontend && npx tsc --noEmit && npx vitest run)
for arg in "$@"; do
  case "$arg" in
    --e2e) step "browser E2E"; .venv/bin/python -I scripts/run_e2e.py ;;
    --docker) step "docker smoke"; python3 -I scripts/smoke_docker.py ;;
    --live) step "live official sources"; MAKENNA_LIVE_SOURCES=1 .venv/bin/python -m pytest -q tests/integration/test_official_backfill.py -k live ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done
step "모든 점검 통과"
