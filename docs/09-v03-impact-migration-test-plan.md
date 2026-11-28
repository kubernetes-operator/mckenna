# v0.3 변경 영향도 · DB Migration · 테스트 계획

기준 문서: `docs/08-branding-mail-history.md` (v0.3 신규 요구사항의 기준), 보조: `01`~`07`.
기준 화면: `mockups/playce-tech-intelligence-v0.3.html` (추가 화면), `mockups/playce-tech-intelligence-v0.2.html` (승인 디자인·UX, 원본 변경 금지).
작성일: 2026-11-28 (KST)

## 0. 착수 시점 현황 (분석 결과)

| 항목 | 상태 |
|---|---|
| 저장소 | `/ai/mckenna` (문서상 경로 `/ai/makenna`와 철자 다름 — 경로 변경은 하지 않음, 미해결 사항에 기록) |
| Git 이력 | `1668ed9 Initial Makenna specification v0.3` 단일 커밋 (main). 작업 브랜치 `feature/v0.3-branding-mail-history` |
| 명세 위치 | 지시된 `/tmp/makenna-v03/makenna`는 존재하지 않음. 저장소의 `makenna-development-kit-v0.3.zip`을 격리 경로에 풀어 비교한 결과 저장소 내용과 동일하며 `.gitignore`, `.env.example` 2개 파일만 저장소에 누락 → 그대로 복원 |
| 기존 구현 | Phase 1~7 미착수. backend/frontend/migrations/tests는 README 자리표시자뿐. **삭제·재개발 대상이 되는 기존 기능 코드는 없음** |
| 승인 UI | v0.2 목업(승인), v0.3 목업(검토 후보, v0.2 + Branding/Mail 메뉴 + Lifecycle 상태 필터 + 발행 헤더 brandBlock) |

v0.2 → v0.3 목업 차이 (diff 확인):
1. 관리자 메뉴에 `Branding(회사 정보)`, `Mail(메일 발송)` 2개 추가. 기존 메뉴/순서 변경 없음.
2. A4 `paper()` 상단에 `brandBlock()` 삽입 — 회사명·로고 모두 비어 있으면 빈 문자열 → v0.2 헤더와 동일.
3. Lifecycle 화면에 상태 필터(전체(최근 5년 종료 포함)/지원 중·예정/최근 5년 지원 종료/미확인) 및 안내 문구 추가, CSV가 같은 필터를 사용.
4. 배너 문구 `v0.3` 표기. 그 외 스타일·레이아웃·색상 변경 없음.

## 1. 요구사항 → 구현 매핑

| # | 요구사항 | 구현 위치 | 비고 |
|---|---|---|---|
| 1 | 회사명/로고 선택 등록 | `backend/makenna/branding.py`, `branding_settings`/`branding_revisions`, `/api/v1/admin/branding*` | 각각 독립 선택. PNG/JPEG/WebP ≤2MB, 실제 decode, PNG 재인코딩, SVG/HTML 거부 |
| 2 | 미등록 시 기존 디자인 | `branding.header_context()` → `None` 이면 템플릿은 v0.2 헤더만 출력 | HTML/PDF/메일 동일 함수 사용 |
| 3 | 발행 당시 이력 보존 | `branding_revisions`(불변, content hash) + `publications.branding_revision_id` 고정 | 로고 삭제/변경은 새 revision → 신규 발행에만 반영 |
| 4 | Sendmail/SMTP Relay | `backend/makenna/mail/transports.py` (Mock / SMTP relay / local sendmail) | STARTTLS/Implicit TLS 필수 검증, 평문 fallback 없음, sendmail 고정 argv·shell 미사용·timeout |
| 5 | 수신자/발송 그룹 | `recipients`, `recipient_groups`, `recipient_group_memberships`, `mail_suppressions`, CSV import | 정규화·중복 제거, 동의/해지, HMAC 해지 토큰 |
| 6 | 발송 이력/실패 재처리 | `mail_campaigns`, `mail_outbox`, `mail_attempts`, `mail/outbox.py` | 일시 실패 backoff + 최대 횟수, 영구 실패 기록, `unknown` 자동 재전송 금지(수동 확인) |
| 7 | 실제 발송 기본 OFF | `MAIL_ENABLED=false`, `MAIL_TRANSPORT=mock`, `MAIL_AUTO_SEND=false`, `mail_settings.enabled=false` | 실제 transport는 enabled + 비-mock + 승인된 캠페인 3중 조건 |
| 8 | 최근 5년 EOS backfill | `lifecycle_backfill_runs`, `lifecycle/backfill.py`, job type `lifecycle_backfill` | 달력 기준 5년, 윤일 처리. 근거 없는 날짜는 저장 거부(Unknown) |
| 9 | 과거 EOS 검색 + 공식 근거 | `lifecycle/query.py`, `GET /api/v1/public/lifecycle` + CSV | 상태/기간/제품/단계 필터, 종료일 내림차순, 각 행 source URL·확인 시각 |
| 10 | Lifecycle 장기 보관 | append-only revision(`superseded_by_id`), 삭제 금지(앱 + PostgreSQL trigger) | 5년은 검색 기본 범위일 뿐 삭제 정책 아님 |

## 2. 변경 영향도

| 영역 | 영향 | 위험 | 대응 |
|---|---|---|---|
| 발행 템플릿(HTML/PDF/MD) | 헤더에 선택적 brand 블록 | 로고로 A4 1장 초과 | 로고 최대 150×48 표시, PDF 페이지 수 검사에 brand 조합 포함 |
| publications | `branding_revision_id` nullable 컬럼 추가 | 기존 발행본 | NULL = 회사 정보 없음 = v0.2 헤더. 기존 행 backfill 불필요 |
| report_revisions.snapshot_manifest | branding revision id/hash 포함 | 없음(신규) | 발행 시 고정 |
| lifecycle_records | 컬럼 추가(date_kind, provenance, edition, distribution, support_conditions, calculation_basis, superseded_by_id, withdrawn_at, backfill_run_id) | 기존 데이터 해석 변경 | 신규 컬럼 기본값: provenance=`unknown`(날짜 없음) / 기존 날짜 존재 시 `official` 승격하지 않고 검토 대상 |
| 공개 API | `/public/lifecycle` 필터 확장 | 공개 범위 | 승인된 스냅샷 데이터만, 수신자 정보 비노출 |
| 관리자 API/RBAC | branding(admin), mail settings(admin), campaign 생성(publisher), 승인(publisher, 요청자와 분리 권장) | 권한 상승 | 서버 측 강제, 감사 로그 |
| Worker | mail worker(outbox polling) 신규, backfill job 신규 | 중복 실행 | outbox 상태 전이 원자적 claim, 캠페인/수신자 unique, idempotency key |
| 설정/Secret | SMTP 계정은 `secret_ref`만 DB에 저장 | 비밀 노출 | 비밀번호 DB·로그·API 응답 미포함, 환경변수/Secret 참조 |
| 프런트엔드 | 관리자 메뉴 2개, Lifecycle 필터, 발행 헤더 | v0.2 UX 훼손 | 기존 메뉴·순서·스타일 유지, 신규 메뉴는 끝에 추가 |
| 운영 | MTA(SPF/DKIM/DMARC), 도메인, 수신자 | 미정 | 실제 MTA 검증은 Phase 7, 승인된 테스트 수신자로만 |

## 3. DB Migration 계획 (Alembic)

현황상 Phase 1 스키마가 없어 v0.3 테이블이 참조할 최소 핵심 테이블을 baseline으로 함께 정의한다. Phase 1 착수 시 이 baseline 위에 이어서 revision을 추가하며 재초기화하지 않는다.

| Revision | 내용 | downgrade |
|---|---|---|
| `0001_core_baseline` | users, audit_logs, products, sources, source_snapshots, product_versions, lifecycle_records(기본), reports, report_revisions, publications | 데이터 삭제 수반 → `MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` 없으면 거부 |
| `0002_v03_branding_mail_lifecycle` | branding_settings/revisions, publications.branding_revision_id, mail_settings, recipients, recipient_groups, memberships, mail_suppressions, mail_campaigns, mail_outbox, mail_attempts, lifecycle_backfill_runs, lifecycle_records 확장 컬럼, PostgreSQL에서 lifecycle_records DELETE 금지 trigger | 동일하게 명시적 플래그 필요 |

원칙: 추가 위주(additive), nullable 또는 서버 기본값으로 무중단 적용, 데이터 삭제 없는 upgrade, 대용량 변경 없음. 운영 적용 전 백업 → `alembic upgrade head --sql` 검토 → staging 적용 → 검증 순서. 운영 DB 적용은 승인 후.

## 4. 테스트 계획

실제 외부 메일, 실제 공식 사이트 호출 없이 실행 가능해야 한다 (네트워크 테스트는 opt-in 마커 `online`).

| 구분 | 케이스 (08 문서 검증 기준 대응) |
|---|---|
| Branding | 없음/회사명만/로고만/동시, 삭제 후 신규 발행만 반영, 과거 발행 불변(hash), HTML·메일 헤더 동일 함수, 2MB 초과·SVG·HTML 위장·손상 이미지·decompression bomb 거부, 재인코딩 결과 hash |
| Mail transport | mock 기본, 설정 미허용 시 실제 transport 생성 거부, SMTP: aiosmtpd 로컬 fixture 수신, STARTTLS 미지원 서버 → 실패(평문 fallback 없음), TLS 검증 실패, 4xx 일시/5xx 영구 분류, 연결 끊김 후 결과 불명 → `unknown`; sendmail: fixture 스크립트로 고정 argv/stdin/timeout/종료코드 |
| Header injection | 주소·이름·제목 CR/LF 거부, 개별 envelope(To에 다른 수신자 없음), 안정적 Message-ID |
| Outbox | 캠페인/수신자 unique, 중복 요청 idempotency, backoff·최대 횟수, unknown 수동 확인 전 재전송 없음, suppression·해지 수신자 skip(`suppressed`), 발송 실패가 발행 상태 불변 |
| Recipients | CSV import 정규화·중복·잘못된 주소 보고, 그룹 분리(weekly/security), 해지 토큰 위조/만료 거부 |
| Lifecycle | 5년 경계 포함/제외, 윤일(2024-02-29 → 2019-02-28), 단계별 행, Unknown(날짜 없음), official 은 근거 URL 필수, calculated 는 계산 근거 필수, 출처 변경 시 revision 추가(덮어쓰기 없음), backfill 재실행 idempotent, 필터·CSV 결과 일치, 삭제 금지 |
| Migration | 빈 DB upgrade head, 테이블/제약 존재, 플래그 없는 downgrade 거부, (가능 시) PostgreSQL 컨테이너에서 동일 검증 및 DELETE trigger |
| API/RBAC | 비인증/viewer의 branding·mail·campaign 거부, publisher만 캠페인 승인, 공개 lifecycle 응답에 수신자/비밀 미포함 |
| UI | v0.2 메뉴·순서 유지 + 신규 2개, brand 없음 시 헤더 DOM이 v0.2와 동일, Lifecycle 필터 |
