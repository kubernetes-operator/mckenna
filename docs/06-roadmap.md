# 단계별 개발 및 검증

| Phase | 구현 | 완료 조건 |
|---|---|---|
| 1 | 모노레포, Compose, FastAPI, Next.js, PostgreSQL, Redis, migrations, 인증 골격 | health, DB migration, 관리자/공개 권한 테스트, 로컬 기동 문서 |
| 2 | Collector framework, source catalog, fixture, K8s/주요 제품/OS 수집 | 원본 저장, 재수집 중복 없음, API 실패 및 stale 표시 |
| 3 | Kubespray matrix, 버전/EOS 및 공개 스냅샷 | tag별 근거, Unknown, CSV, 공식 링크 테스트 |
| 4 | 보안 감시/변경 분석, 수동/주간 scheduler, jobs UI | 신규/수정 권고 감지, 중복 방지, 감시 중지/재개, 알림 |
| 5 | AI Gateway, 주간/긴급 초안, 검증 | AI mock 및 실제 provider 선택, 근거 없는 사실 거부, 100자평 검증 |
| 6 | 승인 목업 기반 UI/Studio, 이미지, PDF/Markdown | 메뉴/편집/복원, 한 페이지 PDF, 출처 링크, 승인 발행 |
| 7 | Helm, 운영 안정화, 공개 포털 | 접근 제어, 배치/복구, 백업 복원, E2E, 운영 문서 |

각 단계 종료 시 STATUS.md에 실행 명령 및 결과, 미해결 사항, 다음 단계 기록. 테스트: unit parser/version/EOS/CVE, integration DB/queue/idempotency, API auth, E2E 공개/관리자/편집/발행, PDF page count, 보안 SSRF/XSS/CSRF, 실패 및 복구. 공식 출처 fixture를 사용하고 실제 인터넷 호출 테스트는 별도 opt-in. 운영 자격증명이나 실제 발행 없이 검증 가능해야 한다. UI는 승인 목업과 시각 비교한다.

v0.3 완료 조건 추가: Phase 3 과거 5년 EOS backfill/검색/CSV/coverage; Phase 6 회사 정보 설정/발행 스냅샷 및 메일 설정·outbox·mock 발송·이력; Phase 7 실제 MTA 연동은 승인된 테스트 수신자로 별도 검증, 운영 발송 기본 OFF.
