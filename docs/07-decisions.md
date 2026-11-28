# 결정 기록
- 승인: 웹 목업 v0.2, 기술 정보에 공식 출처 링크 추가, 프로젝트 경로 /ai/makenna.
- 제안 기본값(확정 전 변경 가능): 제품명 Playce Tech Intelligence, 일요일 13시 수집/18시 발행 후보, 15분 보안 감시, 관리자 승인 발행, 한국어, FastAPI/Next.js/PostgreSQL/Redis/Celery/S3, OIDC, Compose 및 Helm.
- 미결정: 실제 도메인, OIDC 공급자, LLM 공급자/예산, 알림 채널, 보존 기간, 운영 인프라 및 외부 접근 정책, 정확한 출처별 수집 방식. 개발은 mock/환경변수 기반으로 진행하고 운영 연결 전 확정한다.

- v0.3 추가 요구사항: `docs/08-branding-mail-history.md` 필독. 기존 v0.2 승인 원본은 보존. 회사 정보 선택, 메일 발송 기본 OFF, EOS 과거 5년 backfill. 실제 MTA/도메인/수신자 미정.

## 2026-11-28 v0.3 구현 결정
- Phase 1 스키마가 없어 v0.3 테이블이 참조할 최소 핵심 테이블을 `0001_core_baseline`으로 정의. 이후 Phase 1은 이 위에 revision을 추가한다(재초기화 금지).
- 회사 정보는 불변 revision으로 저장하고 발행 시 revision id를 고정. NULL = 회사 정보 없음 = v0.2 헤더.
- 로고는 PNG로 재인코딩하여 content-addressed key(`branding/logo/<sha256>.png`)로 저장, 덮어쓰지 않음.
- 메일 주소는 중복 제거를 위해 전체 소문자 정규화. `-`로 시작하는 local part 거부(sendmail 옵션 주입 방지).
- 캠페인 승인자는 요청자와 달라야 함(기본). 단일 운영자 환경은 `allow_self_approval`로 명시적 허용.
- 결과 불명(`unknown`)은 자동 재전송하지 않고 관리자가 비전달을 확인한 뒤 재처리.
- Lifecycle은 append-only + PostgreSQL DELETE 금지 trigger. 5년은 검색 기본 범위이며 보존 정책 아님.
- 0002 이전에 근거 없이 날짜가 있던 lifecycle 행(현재 0건 예상)은 삭제하지 않고 `calculated` + `LEGACY-PRE-v0.3` 표식으로 검토 대상 처리.
