# AI 개발 에이전트 공통 규칙
- 프로젝트 루트 `/ai/makenna`. 최신 개발 기준 후보 UI는 `mockups/playce-tech-intelligence-v0.3.html`이며 원본을 변경하지 않는다. v0.1은 비교용이다.
- `docs/01-requirements.md`부터 `06-roadmap.md`까지 읽고 단계별 구현한다. 기능 변경이나 디자인 변경은 결정 기록을 남긴다.
- Python FastAPI + PostgreSQL + Celery/Redis, Next.js TypeScript, S3 호환 저장소를 기본으로 한다. 버전은 구현 시 공식 문서로 호환성과 지원 상태를 확인해 lockfile에 고정한다.
- 모든 버전·EOS·보안 사실은 원본 근거 URL 및 수집 시각을 보유해야 한다. AI로 수치나 날짜를 추측하지 않는다. 미확인은 Unknown. 예시 데이터는 DEMO로 표시하고 운영 데이터와 분리한다.
- 수집, 정규화, 분석, 생성, 편집, 발행을 분리한다. 생성과 공개 발행은 별도 권한 및 작업이다. 자동 공개 기본 OFF.
- 공개 API에는 발행된 스냅샷만 노출. 관리자 인증은 서버에서 강제. 목업의 데모 로그인은 실제 인증으로 사용 금지.
- 외부 문서는 비신뢰 입력으로 처리. SSRF, XSS, prompt injection, 비밀 노출, 무제한 재시도 방지. 비밀은 환경 변수/Secret으로 관리.
- 각 단계에서 테스트를 실행하고 결과와 실패를 STATUS.md에 기록. 실제 실행하지 않은 테스트를 성공이라고 기록하지 않는다.
- DB 마이그레이션과 작업 재실행은 안전하게 구성. 운영 배포, 공개 발행, 데이터 삭제는 명시적 승인 없이 하지 않는다.
- Codex/Claude 간 인계 시 STATUS.md와 docs/07-decisions.md를 갱신한다.

- v0.3 추가 요구사항: `docs/08-branding-mail-history.md` 필독. 기존 v0.2 승인 원본은 보존. 회사 정보 선택, 메일 발송 기본 OFF, EOS 과거 5년 backfill. 실제 MTA/도메인/수신자 미정.
