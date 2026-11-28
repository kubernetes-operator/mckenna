# 시스템 구조

```mermaid
flowchart TD
  S[공식 API / RSS / Git / 보안 권고] --> C[Collector adapters]
  W[주간 Scheduler] --> Q[Job queue]
  V[보안 Scheduler] --> Q
  M[관리자 수동 실행] --> Q
  Q --> C --> N[정규화 / 검증 / 중복 제거]
  N --> D[(PostgreSQL)]
  C --> O[(S3 원본 저장소)]
  D --> A[버전 / EOS / 보안 분석]
  A --> G[LLM Gateway + Report Builder]
  G --> E[Report Studio / Revision]
  E --> P[승인 / 발행 스냅샷]
  P --> U[공개 포털 / PDF]
```

Modular monolith: API와 collector/AI worker는 동일 코드베이스, 독립 프로세스. Redis는 큐, PostgreSQL은 작업·결과의 권위 저장소. S3는 원본/이미지/PDF. Scheduler는 환경별 하나만 활성화(Celery Beat 또는 Kubernetes CronJob). KST 기준 주간 cron `0 13 * * 0`, 보안 `*/15 * * * *`; Kubernetes timeZone Asia/Seoul. 후속 작업은 시간 고정이 아닌 의존성 완료 기준. 중복 실행 lock, idempotency key, bounded retry, timeout, 실패 로그, 재시작 복구. 부분 실패는 보고서에 누락과 마지막 성공 시각 표시, 중요 출처 실패 시 발행 차단 또는 명시적 승인.

공개 서비스와 admin API 권한 분리, HTTPS Gateway API/Ingress, OIDC 역할 viewer/editor/publisher/admin. 외부 egress 통제, 출처 allowlist 및 redirect/DNS 검증, private/link-local 차단. Secret은 Git에 보관하지 않는다. HTML sanitize, 이미지 MIME/크기 검사, CSRF 및 rate limit, audit log. 외부 AI 전송은 공개 근거만 기본 허용. AI 모델 및 프롬프트 버전 기록. GPU 불필요(외부 API 가정). 개발 Compose, 운영 Helm; DB/Object Storage 백업과 복구 시험 포함.

v0.3: 발행 스냅샷에 branding revision 포함. Publication -> transactional mail outbox -> 별도 mail worker -> Sendmail SMTP relay. 최초 EOS historical backfill과 주간 incremental 수집은 같은 정규화/근거 저장 경로 사용. 상세는 08 문서.
