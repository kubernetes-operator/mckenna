# 개발 상태

- 기획 및 v0.3 목업 패키징 완료.
- Phase 1~7 본체(수집, 인증, API 서버, 스케줄러, AI, PDF, 운영 배포)는 아직 미구현. 출처 후보 실시간 검증 미실시. 목업 데이터는 예시.
- v0.3 추가 요구사항: `docs/08-branding-mail-history.md` 기준. 기존 v0.2 승인 원본 보존. 실제 MTA/도메인/수신자 미정.

## 2026-11-28 · v0.3 회사 정보 / 메일 / EOS 이력 — 1차 (브랜치 `feature/v0.3-branding-mail-history`)

### 분석
- 지시된 명세 경로 `/tmp/makenna-v03/makenna` 없음 → 저장소의 `makenna-development-kit-v0.3.zip`을 격리 경로에 풀어 비교: 저장소와 동일, `.gitignore`·`.env.example`만 누락되어 복원.
- 기존 구현 코드는 없음(README 자리표시자뿐) → 삭제·재개발 대상 없음. v0.2→v0.3 목업 diff 및 영향도·Migration·테스트 계획: `docs/09-v03-impact-migration-test-plan.md`.

### 구현 (backend/makenna, migrations)
- `branding.py`: 회사명/로고 각각 선택, 둘 다 없으면 `header_context()=None`(v0.2 헤더 유지), 불변 revision + 발행 시 `publications.branding_revision_id` 고정, 로고 PNG/JPEG/WebP ≤2MB·실제 decode·픽셀 제한·PNG 재인코딩, SVG/HTML 거부.
- `mail/`: Mock(기본)·SMTP relay(STARTTLS/Implicit TLS, 인증서 검증 강제, 평문 fallback 없음)·local sendmail(고정 argv, shell 미사용, stdin, timeout). 수신자/그룹(weekly/security/test)/CSV import/동의·해지/HMAC 해지 토큰/suppression. 캠페인 승인(요청자≠승인자, 대상 수 확인) → outbox(캠페인·수신자 unique, 발행·주소·모드 dedupe, 안정적 Message-ID) → worker(backoff + 최대 횟수, 영구 실패, `unknown` 자동 재전송 금지, 수동 재처리). 실제 transport는 `MAIL_ENABLED` + DB `enabled` + 비-mock + 승인 4중 조건.
- `lifecycle/history.py`: 달력 5년 창(윤일 처리), 근거 없는 날짜 거부(official=https 근거 필수, calculated=계산 근거 필수, 그 외 Unknown), append-only revision, backfill run(idempotent, coverage/gaps, partial), 상태/기간/제품/단계 검색(종료일 내림차순), 동일 필터 CSV(수식 주입 방지).
- Alembic `0001_core_baseline`(v0.3가 참조하는 최소 핵심 테이블), `0002_v03_branding_mail_lifecycle`(추가 전용, PostgreSQL lifecycle DELETE 금지 trigger, 플래그 없는 downgrade 거부).

### 테스트 (실제 실행 결과)
- `.venv/bin/pytest -q` → **82 passed, 1 skipped** (skip = PostgreSQL 전용 테스트, 환경변수 미설정 시).
- `MAKENNA_TEST_PG_URL=... pytest -k postgres` (로컬 임시 컨테이너 postgres:17-alpine, 테스트 후 삭제) → **2 passed**: upgrade head, ORM 스키마 일치, lifecycle DELETE trigger 차단.
- SMTP는 127.0.0.1의 aiosmtpd fixture + 테스트용 자체 CA로만 검증. **실제 외부 메일 발송 없음.** 공식 사이트 호출 없음. 테스트 lifecycle 데이터는 가상 FIXTURE 제품·example.test URL만 사용(실제 EOS 날짜 미생성).

### 2차 (같은 날) — Admin/Public API
- `backend/makenna/api/`: FastAPI `create_app()`; `/api/v1/admin/branding`(GET editor+, PATCH admin), `/branding/logo`, `/mail/settings`(GET/PATCH admin, 비밀값 미노출, auto_send 활성화 409), `/mail/test`(mock; 실제 전송은 `MAKENNA_ALLOW_REAL_MAIL=1` 등 전 게이트 필요), `/mail/groups`, `/mail/recipients`(+CSV import, 그룹 멤버 제거), `/mail/campaigns`(publisher, 요청자≠승인자, 대상 수 확인), `/mail/outbox/{id}/retry`, `/admin/jobs`(type=lifecycle_backfill), `/public/lifecycle`(status/end_from/end_to/product/phase/q, `format=csv`), `/public/unsubscribe`(GET 확인 폼만, POST에서 해지).
- RBAC는 서버에서 강제. OIDC verifier 미주입 시 모든 관리자 요청 401(데모 로그인/우회 없음). 관리자 쓰기 작업은 audit_logs 기록(설정 값 자체는 기록하지 않음).
- 공식 출처 adapter가 없으면 backfill은 `partial` + gap "no official source adapter configured" (성공으로 보고하지 않음).
- 테스트: `pytest -q` → **105 passed, 1 skipped** (API 23건 포함). 외부 메일/외부 사이트 호출 없음.

### 3차 (같은 날) — v0.3 화면 (frontend/)
- Next.js 16.4.6 / React 19.3.1 / TypeScript 5.9.3 최소 앱. CSS는 v0.2 목업 원본 그대로(v0.2=v0.3 CSS 동일 확인), 메뉴는 v0.2 순서 유지 + 관리자 `회사 정보`·`메일 발송`만 추가.
- 화면: `/lifecycle`(상태 4종 + 사용자 지정 종료일 범위, 동일 필터 CSV, https 공식 원문 링크만 링크화, 미확인 표시), `/admin/branding`(목업 branding() 구조 + 로고 삭제 + 미리보기), `/admin/mail`(목업 mailPage() 구조 + 수신 그룹/CSV, 발송 이력·상세·승인 확인·실패/불명 재처리 확인), `/admin/lifecycle`(backfill 실행 + gap 표시). 기존 v0.2 메뉴는 자리 화면으로 경로만 유지.
- 백엔드: 로고 미리보기 `GET /api/v1/admin/branding/logo`(editor+, CSP `default-src 'none'`).
- 테스트(실제 실행): `npm run typecheck` 통과, `npx vitest run` **11 passed**, `next build` 성공, `pytest -q` **106 passed, 1 skipped**. 스모크: uvicorn(임시 SQLite FIXTURE) + `next start` 프록시로 공개 lifecycle JSON/CSV 200, 관리자 API 무인증 401, 신규/기존 메뉴 페이지 200, 미정의 메뉴 404, 보안 헤더 확인. 시각 비교(스크린샷)는 미실시.
- 참고: `MAKENNA_API_ORIGIN`은 build 시점에 고정됨(최초 빌드에서 기본값 8000으로 고정되어 스모크 1회 실패 → 재빌드로 해결). jsdom 31은 Node 22.22.2+ 요구로 제외, 컴포넌트 테스트는 서버 렌더링으로 대체.

### 반영 (2026-11-29 KST)
- `feature/v0.3-branding-mail-history` push → PR #1(`main` 대상) 생성 → 사용자 지시로 머지. 방식: merge commit(개별 커밋 보존), 머지 커밋 `dbf9d3d`(GitHub 기록 2026-11-28T20:12:03Z UTC), head `4d03395`.
- 머지 시점 GitHub 상태: 충돌 없음(CLEAN). 저장소에 CI가 없어 원격 자동 검사는 없음 — 테스트 결과는 위 로컬 실행 결과뿐.
- 머지 후 로컬 `main`을 `origin/main`과 fast-forward 동기화. feature 브랜치는 로컬·원격 모두 삭제(필요 시 `git branch feature/v0.3-branding-mail-history 4d03395`로 복구 가능).
- 머지 후 `main`에서 테스트 재실행은 하지 않음(머지 커밋은 feature head와 트리 동일).

### 후속 작업 (2026-11-29, 브랜치 `feature/v0.3-followups`)
- 메일 worker 발송률 제한: `mail_attempts.started_at` 기준 60초 sliding window로 `rate_per_minute` 적용(여러 worker 공유). 초과분은 실패가 아닌 `queued` 유지, 결과에 `deferred_by_rate` 집계.
- 테스트(실제 실행): `pytest -q` → **107 passed, 1 skipped** (신규 1건). 경고 1건은 기존 starlette TestClient deprecation(기능 무관).
- 사용자 결정 반영: 경로 `/ai/mckenna` 통일(AGENTS.md·README·docs), 파일 기반 로그인, Sendmail 연동 준비, PR 자동 머지 → `docs/07-decisions.md`.
- 로컬 개발 인프라 `deploy/docker-compose/compose.yaml`(PostgreSQL 17, Redis 8.2, 127.0.0.1 바인딩, 비밀번호는 사용자 환경에서 주입) + 기동 문서. 검증(실제 실행): 임시 프로젝트로 `compose config`·`up --wait` 두 서비스 healthy, `alembic upgrade head` 성공(exit 0), `redis-cli ping` PONG, 이후 임시 프로젝트 `down -v`로 정리.

### 파일 로그인 (2026-11-29, 브랜치 `feature/file-login`)
- `backend/makenna/auth_file.py`: 계정 파일(아이디:역할:scrypt 해시) 로더(변경 시 자동 재로드, 그룹/기타 쓰기 권한이면 거부), HMAC 서명 세션 쿠키, 세션 연동 CSRF 토큰, 로그인 실패 제한, 해시 생성·파일 점검 CLI.
- API: `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`. 기존 RBAC는 세션 쿠키로 동작하고 변경 요청은 CSRF 헤더 필수. 실패 로그인 감사 로그가 401 롤백에 함께 지워지던 문제를 테스트로 발견해 별도 트랜잭션으로 수정.
- 화면: `/login`(목업에 로그인 화면이 없어 기존 card/editor 클래스 재사용), 관리자 화면 진입 시 세션 확인 후 미로그인 시 로그인으로 이동(`next`는 `/admin` 경로만 허용), 헤더에 사용자·로그아웃.
- 운영 가이드: `docs/10-file-login.md`.
- 테스트(실제 실행): `pytest -q` **128 passed, 1 skipped**(로그인 21건 신규), `tsc` 통과, `vitest` **21 passed**, `next build` 성공. 스모크(임시 계정·임시 비밀값, Next 프록시 경유): 로그인 화면 200, 미로그인 401, 잘못된 비밀번호 401, 로그인 200, CSRF 없는 변경 403, CSRF 포함 200, 로그아웃 후 401, 로그에 비밀번호 노출 0건. 임시 파일·서버 정리 완료.

### Sendmail 연동 준비 (2026-11-29, 브랜치 `feature/sendmail-readiness`)
- 보안 수정: 관리자가 `sendmail_path`를 임의 실행 파일(예: `/bin/sh`)로 바꿀 수 있어 메시지 본문이 명령으로 실행될 수 있었음 → 허용 목록(`SENDMAIL_PATH` 환경 변수 + `/usr/sbin/sendmail`)만 허용. API 변경 요청과 실제 전송 생성 두 곳 모두에서 거부.
- `GET /api/v1/admin/mail/sendmail/check`(admin): 설치·링크·실행 권한·소유자·쓰기 권한 점검, 실제 발송 조건 상태 표시. 프로그램을 실행하지 않고 메일도 보내지 않음(테스트로 검증).
- 메일 발송 화면: 전송 방식이 Sendmail일 때 허용 경로 선택과 연동 점검 버튼.
- 연동 절차: `docs/11-sendmail-integration.md`. 현재 서버에는 `/usr/sbin/sendmail` 없음(확인).
- 테스트(실제 실행): `pytest -q` **134 passed, 1 skipped**(신규 6건), `tsc` 통과, `vitest` **21 passed**, `next build` 성공. 실제 메일 발송 없음.

### 발행 템플릿 회사 정보 적용 (2026-11-29, 브랜치 `feature/brand-templates`)
- `backend/makenna/publishing.py`: 주간/긴급 HTML(목업 `.paper` 구조, PDF 원본)과 메일(HTML+text) 렌더러. 회사 정보는 현재 설정이 아니라 발행본에 고정된 리비전을 사용. 없으면 회사 블록 없이 v0.2 헤더 그대로. 메일 로고는 CID(저장된 로고 hash가 리비전 hash와 다르면 거부)·https URL·표시 안 함 중 선택. 공개 URL은 https만 링크.
- 회사 블록 마크업을 목업 `brandBlock()`과 일치하도록 수정(`class="brand row"` → `class="row"`; `brand` 클래스는 상단 로고용 큰 글꼴이라 다르게 보였음).
- 리포트 본문 생성은 아직 없음(Phase 5/6) → 렌더러는 본문을 인자로 받음. 캠페인 발송 worker와의 연결도 본문 모델 이후.
- A4 한 장 검사: 로컬 Playwright 캐시의 headless Chromium으로 PDF 출력 후 페이지 수 확인(없으면 skip, `MAKENNA_CHROMIUM`으로 지정 가능). DEMO 분량 본문 + 회사 정보 없음/이름/로고/둘 다 4가지 모두 1쪽. 페이지 계산이 넘침을 실제로 잡는지 4배 본문으로 확인(2쪽 이상).
- 테스트(실제 실행): `pytest -q` **149 passed, 1 skipped**(신규 15건).

### 목업 대비 화면 비교 (2026-11-29, 브랜치 `feature/visual-compare`)
- `scripts/visual_compare.py`: 목업 사본(원본 미변경)에 메뉴 이동 스크립트만 붙여 headless Chromium으로 목업과 구현 화면을 1440×900으로 캡처, 공통 영역(상단 헤더, 관리자 사이드바) 픽셀 차이율과 나란히 비교 이미지를 만듦.
- 발견·수정: (1) 제목 위 `PLAYCE / 제목` 라벨 누락 → 목업 `heading()`과 동일하게 추가, (2) 관리자 본문이 짧으면 화면 중간으로 내려가던 문제(목업 CSS `main{margin:auto}`가 grid에서 세로 중앙 정렬) → `app/overrides.css`로 보정(목업 원본 CSS 파일은 그대로). 결정 기록: `docs/07-decisions.md`.
- 의도된 차이(유지): `관리자 데모` → `관리자`, `인증 화면 모의 전환` 문구 제거, 프로토타입 안내 배너 미표시. 공개 EOS 화면의 통계 카드 3개(추적 제품·지원 중·확인 필요)는 아직 없음 → 다음 작업.
- 결과(실제 실행, API 미기동 상태의 화면 틀 비교): 헤더 차이 공개 4.1%·관리자 1.6%(버튼·문구 길이 차이), 사이드바 7.4~7.8%(배너 유무에 따른 위치 차이). 수정 후 재캡처로 라벨·본문 위치가 목업과 같아진 것을 눈으로 확인. 서버 오류 시 영문 `Internal Server Error` 대신 한국어 안내 표시.
- 테스트(실제 실행): `tsc` 통과, `vitest` **22 passed**, `next build` 성공.

### EOS 통계 카드 · API 요청 제한 (2026-11-29, 브랜치 `feature/lifecycle-cards-ratelimit`)
- 공개 EOS 화면에 목업의 통계 카드 3개(추적 제품·지원 중·확인 필요)를 실제 집계로 추가. 검색 조건과 무관하게 기본 5년 범위 전체 기준(API 응답 `summary`).
- 일반 API 요청 제한(`MAKENNA_API_RATE_PER_MINUTE`, 기본 분당 600, IP별, `/healthz` 제외, 429 + Retry-After).
- 버그 수정: Next.js 프록시 뒤에서는 모든 요청이 127.0.0.1로 보여 로그인 IP 제한이 전원 공용이었음 → 한 사람이 5번 틀리면 모두 로그인 불가. 실측 결과 Next.js 재작성 프록시는 `X-Forwarded-For`를 추가하지 않고 클라이언트 값을 그대로 넘김(위조 가능) → 기본은 이 헤더를 믿지 않고, 프록시 경유로 실제 IP를 모를 때는 IP 기준 제한을 건너뜀(아이디 기준 제한은 유지). 앞단 프록시가 헤더를 덮어쓰는 구성에서만 `MAKENNA_TRUSTED_PROXIES`로 신뢰.
- 테스트(실제 실행): `pytest -q` **157 passed, 1 skipped**(신규 8건: 위조 헤더 무시, 프록시 경유 시 전원 잠금 없음, 아이디 제한 유지, 신뢰 프록시 구성 시 IP 제한 동작, 카드 집계가 필터와 무관), `tsc` 통과, `vitest` **23 passed**. 헤더 실측은 임시 echo 서버로 수행 후 정리.

### 수신자 관리 화면 · 메일 대기열 현황 (2026-11-29, 브랜치 `feature/recipients-ui-metrics`)
- API: `POST /api/v1/admin/mail/recipients/{id}/unsubscribe`(admin, 수신 거부 목록 등록 → 이미 대기 중인 발송도 차단, 감사 로그에 주소 미기록), `GET /api/v1/admin/mail/queue`(publisher+, 상태별 건수·지금 보낼 건수·가장 오래된 대기 시간·최근 1시간 시도 결과·분당 한도와 남은 수·확인 필요 건수, 주소 미포함).
- 메일 발송 화면: 수신자 목록(전체/그룹별), 개별 추가(동의 대기로 등록), 그룹 제외, 수신 해지(확인 후), 발송 이력 위에 대기열 현황 한 줄.
- 테스트(실제 실행): `pytest -q` **158 passed, 1 skipped**(신규 1건: 추가·해지·권한·대기열 집계·감사 로그 주소 미기록), `tsc` 통과, `vitest` **24 passed**, `next build` 성공. 로그인 후 실제 화면 클릭 검증은 미실시.

### 로그인 후 브라우저 E2E (2026-11-29, 브랜치 `feature/e2e-admin`)
- `scripts/run_e2e.py` + `scripts/e2e_admin.mjs`: 임시 DB(가상 FIXTURE 데이터, example.test 근거 URL)·임시 계정(무작위 일회용 비밀번호)·임시 비밀값으로 API와 웹을 띄우고, headless Chromium을 DevTools 프로토콜로 직접 조작(추가 npm 패키지 없음). 끝나면 서버·임시 파일 정리. 메일은 mock.
- 시나리오 15개: 미로그인 → 로그인 이동, 잘못된 비밀번호 안내, 로그인 후 원래 화면 복귀, 헤더 사용자 표시, 세션 쿠키 스크립트 접근 불가, 회사명 저장·미리보기, 메일 기본 모의 발송, 수신자 추가(동의 대기), 확인 창 후 수신 해지, 대기열 현황, EOS 통계 카드, backfill partial 보고, 공개 EOS https 근거 링크, 로그아웃, 로그아웃 후 재접근 차단.
- E2E로 발견·수정한 버그: (1) 제품을 고르지 않고 backfill을 실행하면 공식 출처를 하나도 확인하지 않았는데 `succeeded`(성공)로 보고 → 전체 활성 제품 대상으로 돌리고, 출처가 없으면 `partial` + 누락 사유 보고(회귀 테스트 2건), (2) 로그인 화면에서 비밀번호가 틀려도 "로그인이 필요합니다"로 표시 → "아이디 또는 비밀번호가 올바르지 않습니다".
- 결과(실제 실행): 첫 실행 14/15(위 버그), 수정 후 **15/15 통과**. `pytest -q` **160 passed, 1 skipped**, `tsc` 통과, `vitest` **24 passed**.

### 최초 관리자 비밀번호 변경 · 환경 변수 자동 구성 (2026-11-29, 브랜치 `feature/first-login-env`)
- 사용자 요청: 기본 `admin`/`password`로 첫 접속 후 변경, 다른 계정은 사용자가 직접 추가, 환경 변수는 알아서 구성, sendmail은 연동 준비만.
- `init-admin` 명령: 운영자가 터미널에서 입력한 임시 비밀번호(8자 이상)로 `admin` 계정을 `must_change` 표시와 함께 새 파일(600)로 생성. 기본 비밀번호를 코드·저장소에 넣지 않음(조직 규칙·보안).
- `must_change` 계정은 비밀번호 변경 전 인증 API 외 모두 403(서버 강제), 화면은 `/admin/password`로 강제 이동. 변경 API `POST /api/v1/auth/password`(CSRF·현재 비밀번호 확인·5회/15분 제한·12자 이상·흔한 비밀번호 금지), 계정 파일 원자적 재작성(주석·다른 계정 유지, 600), 새 세션 발급·기존 세션 무효, 감사 로그 `auth.password_changed`. 상단에 `비밀번호 변경` 버튼.
- `scripts/init_env.py`: 기본 구성 `.env`(600) 생성(SQLite 또는 `--postgres`, 메일 OFF·mock, 실제 발송 차단, 자동 공개 OFF), 비밀값 무작위 생성·출력 안 함, 덮어쓰기 금지, `--check`/`--template`. `scripts/run_local.sh migrate|api|web|check`. 안내: `docs/12-local-setup.md`.
- 에이전트는 실제 `.env`·계정 파일을 만들지 않음 → 사용자가 위 두 명령을 직접 실행해야 로그인 가능.
- 테스트(실제 실행): `pytest -q` **175 passed, 1 skipped**(신규 15건), `tsc` 통과, `vitest` **26 passed**, `next build` 성공, 브라우저 E2E **18/18 통과**(최초 로그인 강제 변경 3건 추가).

### EOS 공식 출처 수집기 (2026-11-29, 브랜치 `feature/eos-official-sources`)
- 사용자 결정: EOS 공식 출처 = 각 OS·Kubernetes 공식 페이지. 대상: Kubernetes(kubernetes.io/releases), Ubuntu(ubuntu.com/about/release-cycle, 월 단위), RHEL(Red Hat 공식 lifecycle API), Rocky Linux(docs.rockylinux.org/releases — 기존 wiki 주소 404), Windows Server(learn.microsoft.com 버전별 2012~2025). 상세: `docs/13-eos-official-sources.md`.
- `backend/makenna/lifecycle/official.py`: 허용 호스트·https만·리다이렉트 재검사·20초·5MB·재시도 없음, 페이지 동시 수집, 원본 스냅샷(sha256·수집 시각) 보관 후 레코드와 연결, 구조가 바뀌면 오류로 보고, 공식에 없는 값은 저장하지 않고 누락 보고(RHEL 7, Ubuntu 과거 interim, Windows Annual/ESU).
- 백필 개선: 어댑터가 담당 제품에만 실행, 일부 출처 실패 시 `partial`, 전부 실패 시 `failed`. 화면은 월 단위 날짜를 `YYYY-MM`으로 표시, CSV에 `precision` 열 추가, 실행 중 버튼 표시.
- `MAKENNA_OBJECT_DIR` 로컬 저장소: 업로드 로고·원본 스냅샷이 재시작 시 사라지던 문제 해결. `MAKENNA_LIFECYCLE_SOURCES`(init_env 기본 `all`, 코드 기본 꺼짐). 정기 실행 CLI `python -m makenna.lifecycle.official`.
- 실제 공식 사이트 확인(2026-11-29, 임시 DB, 실행 후 삭제): 5개 출처 모두 성공, **85건 저장**(Kubernetes 36, Ubuntu 22, RHEL 9, Rocky 6, Windows 12), 2.6초. 재실행 시 85건 모두 `unchanged`. 기존에 알려진 날짜와 대조(예: WS2012 연장 종료 2023-10-10, K8s 1.28 EOL 2024-10-22, Ubuntu 20.04 표준 지원 2025-05) 일치.
- 테스트(실제 실행): `pytest -q` **201 passed, 6 skipped**(신규 26건; skip 5건은 실제 사이트 opt-in 테스트이며 별도로 `MAKENNA_LIVE_SOURCES=1` 실행 **5 passed**), `tsc` 통과, `vitest` **27 passed**, 브라우저 E2E **18/18**. 테스트용 샘플 페이지는 구조만 흉내 낸 가상 값(9.x, 2099)이다.

### EOS 출처 이용약관 검토 반영 (2026-11-29, 브랜치 `feature/eos-terms`)
- 사용자 결정: RHEL 7 제외. 이용약관 검토 요청에 따라 5개 출처 약관 원문 확인(`docs/13` 표).
- 결과: Kubernetes·Rocky는 공개 라이선스(CC BY / CC BY-SA)로 기본 사용. Ubuntu·Windows Server는 비상업 한정 문구로 법무 확인 전 기본 꺼짐. RHEL은 Red Hat 약관 4(e)의 자동 수집 금지와 충돌해 기본 꺼짐.
- 코드: `all` = 약관 확인 출처만, 제한 출처는 이름으로 직접 지정해야 켜짐. 비공개 라이선스 출처는 원본 사본 미보관(hash·URL·시각만). 공개 EOS 화면에 CC 출처 표시. `init_env` 기본값 `kubernetes,rocky`.
- 테스트(실제 실행): `pytest -q` **202 passed, 6 skipped**, `tsc` 통과, `vitest` **28 passed**.

### RHEL 직접 입력 · 최종 확인일 · 확인 페이지 (2026-11-29, 브랜치 `feature/lifecycle-manual-entry`)
- 사용자 결정: RHEL은 직접 입력. 관리자 EOS 화면에 `공식 날짜 직접 입력` 카드(제품 기본 RHEL, `확인 페이지 열기` 링크, 버전·단계·일/월 단위·종료일·최종 확인일·비고).
- API `GET/POST /api/v1/admin/lifecycle/manual`(admin): https + 제품별 공식 호스트만, 최종 확인일 미래 불가, 제어문자 제거, 감사 로그. 같은 값 재저장 = 최종 확인일만 갱신(뒤로 가지 않음), 다른 날짜 = 새 행 추가·이전 보존.
- DB 마이그레이션 0003(`entry_method`, `entered_by`, 추가만). 입력자는 공개 API에 노출하지 않음.
- EOS 표: `최종 확인일`(KST 날짜)·`확인 페이지` 열 추가, 근거 구분에 자동 수집/직접 입력 표시. CSV에 `entry_method`.
- 테스트(실제 실행): `pytest -q` **215 passed, 6 skipped**(신규 13건), `tsc` 통과, `vitest` **30 passed**, 브라우저 E2E **21/21**(직접 입력 3건 추가, 가상 값 사용).

### Ubuntu 자동 수집 · Windows 직접 입력 · EOS 공개 승인 (2026-11-30, 브랜치 `feature/lifecycle-approval`)
- 사용자 결정: Ubuntu는 자동 수집, Windows Server는 자동 수집 안 함(RHEL처럼 직접 입력), 공개 EOS는 관리자 화면에서 승인.
- 자동 수집 출처 = Kubernetes·Rocky·Ubuntu(`all`과 `init_env` 기본값). RHEL·Windows 수집 코드·접속 허용 호스트 제거, `MAKENNA_LIFECYCLE_SOURCES`에 적으면 시작 시 오류.
- DB 0004(`approved_at`, `approved_by`, 추가만, 기존 행은 승인 대기). 공개 API·CSV는 키별 최신 승인 기록만. 날짜가 바뀌면 재승인 전까지 이전 승인 날짜 공개.
- API `GET /api/v1/admin/lifecycle`(승인 상태 포함), `POST /api/v1/admin/lifecycle/approve`(admin, 감사 로그 `lifecycle.approve`, 대체된 기록 승인 거부).
- 관리자 EOS 표: `선택`·`공개 상태` 열, `선택 승인`, `이 목록의 대기 항목 모두 승인`, `현재 공개: <날짜>` 표시. 공개 화면에는 승인 UI 없음.
- 테스트(실제 실행): `pytest -q` **218 passed, 4 skipped, 1 warning**(승인 신규 4건, RHEL/Windows 파서 테스트 제거), `tsc` 통과, `vitest` **32 passed**, 브라우저 E2E **26/26**(승인 시나리오 5건 추가, 가상 값 사용). 실제 공식 사이트 점검(선택 실행) **3 passed**(Kubernetes·Ubuntu·Rocky).

### 공개 취소 · 확인 방법 · 컨테이너 배포 준비 (2026-11-30, 브랜치 `feature/unpublish-deploy`)
- 공개 취소: `POST /api/v1/admin/lifecycle/unpublish`(admin, 감사 로그 `lifecycle.unpublish`), DB 0005(`unpublished_at`, `unpublished_by`, 추가만). 키 단위로 숨겨 이전 승인 날짜가 다시 나오지 않음. 다시 승인하면 공개. 관리자 표 `선택 공개 취소`(확인 창), 상태 `공개 취소됨`.
- 배포: `deploy/docker/api.Dockerfile`·`web.Dockerfile`(비root, healthcheck, 비밀값 미포함), `deploy/docker-compose/compose.app.yaml`(postgres → migrate → api → web, 웹만 127.0.0.1:3000 공개), `.dockerignore`, `scripts/init_env.py --docker`.
- 확인: `scripts/verify.sh [--e2e] [--docker] [--live]`, `scripts/smoke_docker.py`. 문서 `docs/14-deploy.md`.
- 테스트(실제 실행): `pytest -q` **222 passed, 4 skipped**(공개 취소 3건·init_env docker 1건 추가), `tsc` 통과, `vitest` **32 passed**, 브라우저 E2E **28/28**(공개 취소 2건 추가), 컨테이너 점검 `smoke_docker.py` **9/9**(빌드·기동·최초 관리자·로그인·변경 전 403·비밀번호 변경·변경 후 200, 임시 프로젝트 삭제까지).

### Kubernetes(Argo CD) 배포 (2026-11-30, PR #16~#18)
- `deploy/k8s`(kustomize: postgres StatefulSet, api·web Deployment, PVC, ConfigMap, HTTPRoute) + `deploy/argocd/mckenna.yaml`. 비밀값은 사용자가 `create-secret.sh`로 생성(git에 없음).
- 승인 후 실행: 이미지 푸시(`registry.local.cloud:5000/mckenna/*:d20695944d45`), Argo CD 등록, 공용 인증서에 `newsletter.studiobasa.com` 추가.
- 확인(실제 실행): Argo CD Synced/Healthy, Pod 3개 Running, DB `0005_lifecycle_unpublish`, 계정 파일 `admin`(must_change), `https://newsletter.studiobasa.com/login` 200, 공개 EOS API 200(승인 전이라 0건), 잘못된 로그인 401, 기존 도메인 https 200 유지.

### 로그인 잠금 남은 시간 표시 (2026-11-30, 브랜치 `feature/login-lock-time`)
- 429 응답에 `Retry-After`·`detail.retry_after`(정확한 남은 초), 로그인 화면 카운트다운 + 버튼 잠금, 비밀번호 변경 화면도 남은 시간 표시. 잠금 규칙(15분 내 5회)은 유지.
- 운영 서버 admin 재생성(사용자 실행) 확인: `admin admin must_change`.
- 테스트(실제 실행): `pytest -q` **223 passed, 4 skipped**, `tsc` 통과, `vitest` **33 passed**, 브라우저 E2E **30/30**(잠금 표시 2건 추가).

### 비밀번호 최소 8자 (2026-11-30, 브랜치 `feature/password-min-8`)
- 사용자 결정: 최소 길이 12 → 8자. 흔한 비밀번호·아이디 포함·반복 문자 금지와 로그인 잠금은 유지.
- 테스트(실제 실행): `pytest -q` **226 passed, 4 skipped**, `tsc` 통과, `vitest` **33 passed**, 브라우저 E2E **30/30**.

### 운영 반영 · 계정 파일 권한 수정 (2026-11-30, PR #23·#24)
- 7a96321ea12c(비밀번호 8자) 반영 후 점검에서 계정 파일 `rw-rw----` 발견: Pod `fsGroup`이 재시작마다 그룹 쓰기 권한을 붙여 API가 계정 파일을 거부(로그인 불가). 0d608c045631 반영 때부터 발생한 것으로 추정.
- 수정(승인 후): fsGroup 제거, prepare-data initContainer가 계정 파일 600 설정. 반영 후 `-rw-------`, 계정 파일 읽기 정상(`admin` must_change) 확인.

### 정기 자동 수집 + 지금 수집 (2026-11-30, 브랜치 `feature/collect-jobs`)
- 관리자 > 작업 관리(`/admin/jobs`): 자동 수집 대상·정기 일정·마지막 정기 수집 카드, `지금 수집`(전체/제품 선택), 수집 이력(정기/수동, 실행자, 제품별 결과).
- API `GET /api/v1/admin/jobs`(admin). CLI `--triggered-by scheduler`. `MAKENNA_COLLECT_SCHEDULE`(표시용).
- k8s CronJob `collector` 매일 06:00 KST(Forbid, backoffLimit 1, activeDeadline 600s, objects 하위 경로만 마운트).
- 테스트(실제 실행): `pytest -q` **228 passed, 4 skipped**, `tsc` 통과, `vitest` **34 passed**, 브라우저 E2E **31/31**.

### 로드맵 2단계: 버전 추적 (2026-11-30, 브랜치 `feature/phase2-versions`)
- `backend/makenna/versions/releases.py`: 공식 GitHub 릴리스 11개 프로젝트, semver 태그만, 근거 URL·hash·확인 시각, 승인 후 공개. `makenna.collect` 통합 정기 수집 명령. DB 0006.
- 화면: 공개 `/versions`, 관리자 버전 추적(승인/공개 취소), 작업 관리 수집 종류 선택·이력 종류 열. 문서 docs/16.
- 테스트(실제 실행): `pytest -q` **233 passed, 15 skipped**(skip 15 = 실제 사이트 선택 테스트), 실제 GitHub 점검 11/11(선택 실행), `vitest` **36 passed**, E2E **33/33**.
- 운영 미반영(배포 승인 대기). CronJob 명령 `makenna.collect` 변경도 배포 때 함께.

### 출처 관리 · 대시보드 (2026-11-30, 브랜치 `feature/sources-dashboard`)
- 관리자 출처 관리(`/admin/sources`): 수집기 카탈로그 기준 출처 목록(EOS·버전·직접 입력), 사용 여부, 마지막 성공·원본 hash·최근 실패, 공식 사이트 링크, `연결 테스트`(카탈로그 키만 허용 → 임의 URL 불가, 저장 안 함, 감사 로그).
- 관리자 대시보드(`/admin/dashboard`): 추적 제품·최근 7일 신규 릴리스·승인 대기·90일 이내 EOS, 다가오는 EOS(180일, D-30/90/180 구분, 승인된 기록만), 확인 필요(승인 대기·수집 실패), 최근 수집.
- API `GET /api/v1/admin/dashboard`, `GET /api/v1/admin/sources`, `POST /api/v1/admin/sources/test`.
- 테스트(실제 실행): `pytest -q` **235 passed, 15 skipped**, `vitest` **36 passed**, E2E **35/35**.

### 로드맵 4단계: 보안 권고 (2026-11-30, 브랜치 `feature/phase4-security`)
- 출처: Kubernetes 공식 CVE 피드, 10개 프로젝트 GitHub 보안 권고, CISA KEV. 우선순위 P0~P3/미확인, 변경 추적(advisory_revisions), 승인 시점 snapshot 공개, 공개 취소, 보안 감시 on/off(15분, CronJob은 배포 승인 후). DB 0007. 문서 docs/17.
- 화면: 공개 `/security`, 관리자 보안 권고, 작업 관리 보안 감시·수집 종류, 대시보드 긴급 권고, 출처 관리에 보안 출처·연결 테스트.
- 테스트(실제 실행): `pytest -q` **240 passed, 27 skipped**, 실제 출처 점검 12/12(선택 실행), `vitest` **39 passed**, E2E **38/38**.

### 운영 반영 30b3bc2cc27d (2026-11-30, PR #31, 승인 후)
- 버전 추적·출처 관리·대시보드·보안 권고 반영, DB 0007, 정기 수집 통합 명령(`makenna.collect`), CronJob `security-watch`(15분, 보안 감시 OFF면 즉시 종료).
- 확인(실제 실행): 통합 수집 1회 — EOS 동일, 버전 922건, 보안 권고 347건(P0 1 · P1 10 · P2 86 · P3 196 · 미확인 54), 모두 승인 대기. 공개/관리자 화면 200.

### 로드맵 3단계: Kubespray 호환성 (2026-11-30, 브랜치 `feature/phase3-kubespray`)
- 최근 안정판 태그 4개 × 커밋 SHA 고정 설정 파일 → 13개 컴포넌트 기본값·Kubernetes 지원 범위, 값마다 파일·줄 링크. Jinja 미실행(정해진 5개 형식만 해석, 나머지 미확인). 승인 후 공개, 내부 검증 수동 표시. DB 0008. 문서 docs/18.
- 테스트(실제 실행): `pytest -q` **243 passed, 28 skipped**, 실제 Kubespray 점검 1/1(선택 실행), `vitest` **40 passed**, E2E **40/40**.

### 로드맵 6단계(1): 리포트 편집 · 발행 (2026-11-30, 브랜치 `feature/phase6-reports`)
- 주간/보안 초안을 승인된 데이터로만 생성, 사실 잠금 편집(문구·항목 선택·순서), 수정본·충돌 검사·복원, publisher 승인·발행(HTML/MD, Chromium 있으면 PDF A4 1장 검사), 정정 발행·철회, 공개 리포트 API. DB 0009. 화면: 리포트 편집(Studio), 발행 이력. 문서 docs/19.
- 테스트(실제 실행): `pytest -q` **248 passed, 28 skipped**(Chromium PDF 1장 테스트 포함), `vitest` **42 passed**, E2E **45/45**(초안→저장→승인→발행).

### 로드맵 6단계(2): 공개 포털 (2026-11-30, 브랜치 `feature/phase6-portal`)
- 공개 홈(`/`, 목업 hero·지표 4개·최신호·Security Watch·최근 버전 변경, 공개 승인 데이터만), 주간 뉴스레터(`/weekly`, 발행본 A4·인쇄·MD/PDF), 아카이브(`/archive`). API `GET /api/v1/public/home`.
- 이로써 목업의 공개 메뉴 7개·관리자 메뉴 11개 화면이 모두 실제 데이터로 동작.
- 테스트(실제 실행): `pytest -q` **249 passed, 28 skipped**, `vitest` **42 passed**, E2E **48/48**.

### 운영 반영 fe7a60c4e392 (2026-11-30, PR #36, 승인 후)
- Kubespray 호환성·리포트 편집/발행·공개 홈/주간/아카이브 반영, DB 0009.
- 확인(실제 실행): Kubespray 수집 1회 — v2.32.0·v2.31.0·v2.30.0·v2.29.1 4개 태그, 13개 컴포넌트 모두 해석(미확인 0), 승인 대기. 공개·관리자 신규 화면 200. 공개 홈은 승인된 데이터만 집계(현재 EOS만 승인 상태).

### 로드맵 5단계: AI 초안 (2026-11-30, 브랜치 `feature/phase5-ai`)
- AI 게이트웨이(`makenna/ai/gateway.py`): mock 기본, anthropic(공식 SDK 2.14.0, structured outputs, 서버측 fallback). 입력=리포트의 승인된 사실만, 출력 스키마 검증 + 근거 없는 버전·날짜·ID 거부 + 100자평 길이 검사. 제안만 하고 자동 적용 안 함. 호출 기록 `ai_executions`(DB 0010). 리포트 편집 화면 `선택 블록 AI 재생성`·`적용`. 문서 docs/20.
- 테스트(실제 실행): `pytest -q` **252 passed, 28 skipped**(실제 Claude 호출 없음: mock과 가짜 SDK 클라이언트로 요청 형태·거부·거절 처리 확인), E2E **50/50**.

### 로드맵 7단계: 운영 안정화 (2026-11-30, 브랜치 `feature/phase7-ops`)
- API 이미지에 Chromium+Noto CJK → 운영에서도 PDF 생성·A4 1장 검사(컨테이너 비root 실측 1쪽). api 메모리 한도 1.5Gi.
- 백업 CronJob `db-backup`(03:30 KST, pg_dump + app data, 14개 보관, PVC `mckenna-backup`), 복구 절차 docs/21.
- `/metrics`(내부 전용) + ServiceMonitor(cluster Prometheus), 대시보드 "정기 수집 지연" 경고(36시간).
- 테스트(실제 실행): `pytest -q` **254 passed, 28 skipped**, E2E **50/50**, 컨테이너 점검 **9/9**.

### 운영 반영 85573194f7b4 + 정기 수집 수정 (2026-12-02)
- 반영(승인 후, PR #39·#40): AI 초안(mock)·운영 안정화, DB 0010, Chromium, `db-backup`, ServiceMonitor.
- 발견: 12-01·12-02 06:00 정기 수집 Job이 "실패"로 표시되고 2번씩 실행됨. 원인 — 버전·보안·Kubespray는 성공, EOS는 공식 출처 3곳 모두 정상이었으나 "전체" 대상에 버전 추적용 제품 10개(EOS 출처 없음)가 포함돼 `partial` → 종료 코드 1 → Job 재시도(backoffLimit 1).
- 수정(브랜치 `fix/eos-scope`): EOS 대상 = 켜진 EOS 공식 출처만(CLI·화면 공통), 수집 CronJob 재시도 없음(backoffLimit 0). 테스트 `pytest -q` **255 passed, 28 skipped**.

### 운영 반영 faaf6c3b7b24 · 전체 단계 완료 확인 (2026-12-02, PR #41·#42, 승인 후)
- 정기 수집 수정 반영, 실패 Job 2개(Pod 4개) 정리 → Argo CD **Synced/Healthy**.
- 확인(실제 실행): 백업 1회 성공(DB dump 249KB + app data 72KB, 파일명 시각은 UTC), 통합 수집 1회 EOS·버전·보안·Kubespray **모두 succeeded**, `/metrics` 정상·공개 사이트에서는 404(비공개), 공개·관리자 화면 200.
- 로드맵 1~7단계 전체 구현 완료. 남은 운영자 결정: 실제 MTA(메일)·`LLM_API_KEY`(실제 AI)·`GITHUB_TOKEN`(수집 한도)·Prometheus 알림 규칙.

### 자동화 · 알림 (2026-12-02, 브랜치 `feature/automation-alerts`)
- F01: CronJob `weekly-draft`(일 13:00 KST) 전체 수집 + 주간 초안 1회 생성(발행은 사람). F02: 신규·변경 P0/P1 권고·수집 실패·주간 초안을 대시보드 알림으로(중복 없음, DB 0011). 백업 파일명 KST.
- 테스트(실제 실행): `pytest -q` **257 passed, 28 skipped**, `vitest` **42 passed**, E2E **50/50**.

### 운영 반영 7de33766fa8b (2026-12-02, PR #44·#45, 승인 후)
- 주간 자동화·알림 반영: DB 0011, CronJob `weekly-draft`(일 13:00), 백업 TZ=Asia/Seoul. Argo CD Synced/Healthy, 대시보드 200, 알림 API 로그인 없으면 401. 주간 초안 생성은 첫 일요일(12-06 13:00)에 실제 동작(지금 실행하지 않음).

### OS 보안(연장 포함) · 기술 뉴스 top 3 (2026-12-02, 브랜치 `feature/os-security-news`)
- OS 보안 공지: Ubuntu USN(ESM/Pro 표시), Rocky errata, RHEL Security Data API(CC BY 4.0, 출처 표시) → 기존 보안 권고 흐름(우선순위·KEV·변경 추적·승인·알림)에 통합. Windows(MSRC)는 이용 조건 미확인으로 보류. RHEL 연장 스트림은 패키지 이름에 없으므로 버전만 표시(추측 제거).
- 기술 뉴스: Hacker News 상위 3건(인프라 키워드) → 주간 초안 "토픽 참고" 블록. DB 0012.
- 실제 출처 점검: Ubuntu 20·Rocky 20·RHEL 41건, 뉴스 상위 3건 정상(USN API 최대 20건 확인 후 반영).
- 테스트(실제 실행): `pytest -q` **260 passed, 28 skipped**(+선택 실제 점검 4/4), `vitest` **43 passed**, E2E **50/50**.

### 운영 반영 63c644619a2c (2026-12-02, PR #47·#48, 승인 후)
- OS 보안·기술 뉴스 반영, DB 0012. 확인(실제 실행): 보안+뉴스 수집 1회 — OS 권고 81건 추가(RHEL P1 3·P2 33·P3 5, Rocky P2 20, Ubuntu 미확인 20), 뉴스 17건(상위 3건 정상), 신규 RHEL Critical 3건 긴급 알림 생성. Argo CD Synced/Healthy.
- 사용자 결정: Windows 보안(MSRC)은 법무 확인 후 결정(현재 미수집).

### 회사 이미지 · A4 확인 (2026-12-04, 브랜치 `feature/company-images`)
- F09 "회사 이미지": 리포트 블록마다 그림 한 장(업로드 검증·재인코딩, 출처·권리 표기 필수, 크기 3단계). 발행 HTML/PDF에 포함, 공개 웹은 공개 중인 호의 그림만. DB 0013.
- "A4 확인" 버튼(발행과 같은 PDF 렌더로 쪽수 확인). 실제 이번 주 데이터로 측정 시 그림 1장만 넣어도 2쪽 → 인쇄 전용 규칙 추가(목업 CSS는 그대로), 측정 결과 큰 그림 포함 1쪽.
- 테스트(실제 실행): `pytest -q` **266 passed, 32 skipped**(skip = 선택 실제 출처 점검·PostgreSQL 전용), `vitest` **45 passed**, `tsc` 통과, E2E **54/54**(이미지 업로드→블록 표시→저장→A4 확인 1쪽(실제 PDF)→발행→공개 주간에 공개 경로로 표시). PostgreSQL 마이그레이션 테스트(로컬 임시 postgres:17 컨테이너, 0013 포함) **6 passed**.

### 운영 반영 61733acb1510 (2026-12-04, PR #50·#51, 승인 후)
- 회사 이미지·A4 확인 반영, DB 0013. Argo CD Synced/Healthy. 확인(실제 실행): 공개 홈·리포트 편집 200, 이미지 목록 API 로그인 없으면 401, 공개되지 않은 그림 404.
- 참고: 첫 push 때 태그를 잘못 입력해 `61733ac2b3c5` 태그도 레지스트리에 올라감(내용은 같음, 사용 안 함, 삭제하지 않음). 배포는 커밋 태그 `61733acb1510`.
- 첫 주간 리포트 초안 `weekly-2026-w49-3`(사용자 요청) 생성: 기간 2026-11-28~12-04, 승인된 데이터만(컴포넌트 runc 1.6.0, EOS 3건, 보안 0건, 뉴스 3건). 수정본 2에 사실만 쓴 토픽·100자평(109자) 작성, 필수 오류 없음, A4 확인 1쪽. **승인·발행은 하지 않음**(사람이 결정). 이전에 사용자가 만든 초안 w49·w49-2(뉴스 블록 이전)는 그대로 둠.

### 승인 흐름 · 표시 개수 · 토픽 자동 작성 (2026-12-04, 브랜치 `feature/report-fit-approvals`)
- 사용자 피드백 반영: 리포트 승인 때 A4 검사(승인 후 발행 막힘 해소), 표 표시 개수 + "A4에 맞추기", 초안 생성 때 토픽 제목·100자평 자동 작성(사실만, 규칙 기반), 보안 승인 화면에서 승인 대기 30건이 500건 제한에 가려지던 버그 수정.
- 실제 데이터 확인: 사용자 초안 w49-4(보안 12건)는 2쪽 → A4에 맞추기로 보안 7건, 1쪽. 자동 100자평 107자.
- 테스트(실제 실행): `pytest -q` **272 passed, 32 skipped**, `vitest` **47 passed**, `tsc` 통과, E2E **56/56**.

### 운영 반영 34b64f22bb13 (2026-12-04, PR #53·#54, 승인 후)
- Argo CD Synced/Healthy, DB 변경 없음. 확인(실제 실행): 보안 승인 대기 0 → **30**(Ubuntu 미확인 공지, 이전에는 500건 제한에 가려짐), 대시보드 승인 대기 보안 30·호환성 4.
- 새 규칙 초안 `weekly-2026-w49-5`(사용자 승인) 생성: 토픽 자동 작성(107자), A4 자동 맞춤(보안 30건 중 6건 표시·24건 생략), 필수 오류 없음, A4 1쪽. 승인·발행은 하지 않음. 기존 w49·w49-2·w49-3·w49-4는 그대로(w49-4는 승인됐지만 2쪽이라 발행 불가 → A4에 맞추기 후 저장·재승인 필요).

### 빈 버전 표 문구 (2026-12-04, 브랜치 `feature/empty-version-text`)
- 주간 버전 표(02·03)가 비면 "금주에 발표된 버전 정보는 없습니다." 표시. 테스트(실제 실행): `pytest -q` **273 passed, 32 skipped**, `vitest` **48 passed**, `tsc` 통과, E2E **56/56**.

### 운영 반영 2abd72a0b489 (2026-12-04, PR #56·#57, 승인 후)
- 빈 버전 표 문구 반영. Argo CD Synced/Healthy. 확인(실제 실행): 초안 w49-5의 "02 / Kubernetes & Kubespray"가 "금주에 발표된 버전 정보는 없습니다."로 렌더됨.

### 미해결 / 다음
1. ~~OIDC verifier~~ → 파일 로그인으로 대체(구현 완료). 계정 파일·`MAKENNA_SESSION_SECRET`은 운영자가 설정해야 동작. 로그인 실패 제한은 단일 프로세스 메모리 기준. 공개 lifecycle은 관리자 승인 기록만 노출(2026-11-30 구현). CSRF는 세션 기반으로 적용, 일반 API rate limit은 미적용.
2. 화면 시각 비교·로그인 후 브라우저 E2E는 스크립트로 실시(위 참조, CI 없음 → 수동 실행). 수신자 개별 추가/해지 UI는 구현 완료. 캠페인 생성 UI(발행 이력 화면과 연결)는 Publications 화면(Phase 6) 구현 시 추가.
3. ~~발행 템플릿 brand 블록 및 A4 1장 검사~~ → 렌더러·검사 구현 완료. 실제 리포트 본문·PDF 저장(S3)·발송 worker 연결은 Phase 5/6.
4. ~~실제 EOS 출처 adapter~~ → 자동 수집 Kubernetes·Rocky·Ubuntu, 직접 입력 RHEL·Windows Server(2026-11-30 사용자 결정). RHEL 7은 제외.
5. 실제 MTA 연동: 발신 도메인, relay host, SPF/DKIM/DMARC, 승인된 테스트 수신자 미정 → 별도 승인 후 Phase 7에서 검증.
6. 환경 변수 전체 구성은 `scripts/init_env.py`(`--template`)로 제공. `.env.example`은 조직 규칙상 에이전트가 수정하지 않음(필요하면 담당자가 `--template` 출력으로 갱신).
7. ~~경로 철자 차이~~ → 2026-11-29 `/ai/mckenna`로 통일(해결).
8. 메일 대기열 현황·발송률 제한은 구현 완료. bounce/DSN 수집은 미구현(상태·hook만 존재, 실제 MTA 결정 후).
