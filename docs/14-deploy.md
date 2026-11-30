# 확인 방법 · 다른 서버 배포

2026-11-30 사용자 요청: 확인 방법을 정리하고, 모든 내용을 git에 저장하고, 다른 곳에서도 배포해 쓸 수 있게 준비한다.

## 1. 무엇이 git에 있나
저장소(`kubernetes-operator/mckenna`)에 다음이 모두 들어 있다. 비밀값·계정 파일·DB·`.env`는 `.gitignore`로 제외된다.

| 구분 | 위치 |
|---|---|
| 백엔드 API (FastAPI) · DB 마이그레이션 | `backend/makenna`, `migrations/`, `alembic.ini` |
| 웹 화면 (Next.js) | `frontend/` |
| 컨테이너 이미지 · 배포 구성 | `deploy/docker/*.Dockerfile`, `deploy/docker-compose/compose.app.yaml` |
| 환경 변수 생성 · 실행 · 점검 스크립트 | `scripts/init_env.py`, `scripts/run_local.sh`, `scripts/verify.sh`, `scripts/smoke_docker.py`, `scripts/run_e2e.py` |
| 요구사항 · 결정 기록 · 진행 상황 | `docs/`, `docs/07-decisions.md`, `STATUS.md` |
| AI 개발 에이전트 지침 (Claude Code / Codex 공통) | `AGENTS.md`, `CLAUDE.md` |

다른 PC에서 이어서 개발할 때: `git clone` 후 저장소 폴더에서 `claude`(또는 `codex`)를 실행하면 `CLAUDE.md` → `AGENTS.md`, `STATUS.md`, `docs/07-decisions.md`를 읽고 지금까지의 결정과 진행 상태를 그대로 이어받는다.

## 2. 확인 방법
### 자동 점검
```bash
cd /ai/mckenna
scripts/verify.sh            # 백엔드 pytest + 화면 타입 검사(tsc)·단위 테스트(vitest)
scripts/verify.sh --e2e      # + 로그인부터 EOS 승인·공개 취소까지 실제 브라우저로 확인(임시 서버, 가상 데이터)
scripts/verify.sh --docker   # + 컨테이너 이미지 빌드·기동·로그인·비밀번호 변경 확인(임시 프로젝트, 끝나면 삭제)
scripts/verify.sh --live     # + 실제 공식 EOS 사이트 구조 점검(외부 읽기 접속)
```
### 화면에서 직접 확인 (배포 후)
1. `http://<주소>/login` → `admin` / 임시 비밀번호 → 비밀번호 변경 화면으로 자동 이동하는지
2. 관리자 > EOS / Lifecycle → `Backfill 실행` → Kubernetes·Rocky·Ubuntu 기록이 `승인 대기`로 보이는지
3. `공식 날짜 직접 입력`에서 RHEL·Windows Server 입력 → `확인 페이지 열기` 링크
4. `이 목록의 대기 항목 모두 승인` 또는 `선택 승인` → `공개 포털 보기`의 EOS 화면에 표시되는지
5. `선택 공개 취소` → 공개 화면에서 사라지는지, 다시 승인하면 돌아오는지
6. 메일 발송 화면이 `모의 발송`(실제 발송 안 함)인지
### 서버 상태
```bash
cd deploy/docker-compose
docker compose -f compose.app.yaml ps          # postgres/api/web 이 healthy, migrate 는 Exited(0)
docker compose -f compose.app.yaml logs -f api
```

## 3. 다른 서버에 배포 (Docker Compose)
필요한 것: Docker Engine + Compose v2, git, python3(환경 파일 생성용). 외부에서 접속하려면 https 프록시(아래 5절).

```bash
git clone https://github.com/kubernetes-operator/mckenna.git /ai/mckenna
cd /ai/mckenna
python3 -I scripts/init_env.py --docker          # deploy/docker-compose/.env (600, 비밀값 자동 생성, 화면에 출력 안 함)
cd deploy/docker-compose
docker compose -f compose.app.yaml build
docker compose -f compose.app.yaml run --rm api python -m makenna.auth_file init-admin /data/secrets/users
#   ↑ 임시 비밀번호를 직접 입력(예: password). 첫 로그인 때 바꿔야 함
docker compose -f compose.app.yaml up -d --wait
```
- 구성: `postgres`(DB) → `migrate`(DB 구조 갱신 후 종료) → `api`(외부 포트 없음) → `web`(기본 `127.0.0.1:3000`).
- 데이터 위치: Docker 볼륨 `makenna_pgdata`(DB), `makenna_appdata`(계정 파일·로고·공식 페이지 원본).
- 기본값: 메일 OFF + 모의 발송, 자동 공개 OFF, EOS 자동 수집 kubernetes·rocky·ubuntu, 쿠키 Secure=true.
- `.env` 값 변경(포트, 공개 주소, 메일 등)은 운영자가 직접 편집한 뒤 `docker compose -f compose.app.yaml up -d`.
- 쿠키가 Secure라서 **https 또는 `http://localhost`** 에서만 로그인된다. 프록시 없이 원격 http로 잠깐 시험할 때만 `.env`의 `MAKENNA_COOKIE_SECURE=false`(시험 후 되돌림).

### 업데이트
```bash
cd /ai/mckenna && git pull
cd deploy/docker-compose
docker compose -f compose.app.yaml build
docker compose -f compose.app.yaml up -d --wait   # migrate 가 새 DB 마이그레이션을 먼저 적용(추가만 하는 방식)
```

### 백업 / 복원
```bash
docker compose -f compose.app.yaml exec -T postgres pg_dump -U makenna -Fc makenna > makenna-$(date +%F).dump
docker run --rm -v makenna_appdata:/data -v "$PWD":/b alpine tar czf /b/appdata-$(date +%F).tgz -C /data .
# 복원: pg_restore -U makenna -d makenna --clean (기존 데이터를 덮어씀 — 실행 전 확인)
```
백업 파일에는 계정 해시와 개인정보(수신자)가 들어 있으므로 권한을 제한해 보관한다.

## 4. 레지스트리 없이 이미지 옮기기
```bash
docker save makenna-api:0.3 makenna-web:0.3 | gzip > makenna-images-0.3.tgz
# 대상 서버: gunzip -c makenna-images-0.3.tgz | docker load  → 3절에서 build 대신 바로 up
```
사내 레지스트리에 올리려면 `.env`의 `MAKENNA_API_IMAGE`/`MAKENNA_WEB_IMAGE`를 레지스트리 주소로 바꾸고 운영자가 직접 `docker login` 후 `docker compose -f compose.app.yaml push`. 외부 시스템에 올리는 작업이라 에이전트는 승인 없이 실행하지 않는다.

## 5. https 프록시 예시 (nginx)
```nginx
server {
  listen 443 ssl;
  server_name <공개 도메인>;
  ssl_certificate     /etc/ssl/<인증서>.crt;
  ssl_certificate_key /etc/ssl/<인증서>.key;
  location / {
    proxy_pass http://127.0.0.1:3000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
  }
}
```
IP 기준 로그인 제한을 프록시 뒤에서 쓰려면 docs/10의 `MAKENNA_TRUSTED_PROXIES` 설명을 따른다.

## 6. 아직 없는 것
- Kubernetes(Helm) 배포: `deploy/helm`은 예정. 랩 클러스터 설치는 조직 규칙상 대상·네임스페이스를 승인받은 뒤 진행.
- 정기 EOS 수집(cron/worker) 컨테이너: 현재는 관리자 화면의 `Backfill 실행` 또는 `docker compose -f compose.app.yaml run --rm api python -m makenna.lifecycle.official`.
- Sendmail: 이미지에 포함하지 않음(메일은 모의 발송). 실제 발송은 MTA 결정·승인 후(docs/11).
