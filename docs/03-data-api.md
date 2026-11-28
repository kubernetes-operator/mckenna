# 데이터 모델 및 API 계약 초안

UUID PK, UTC timestamptz, 표시 KST. Alembic 마이그레이션. 모든 근거 연결은 source_snapshot ID로 추적한다.

| 테이블 | 주요 필드 및 제약 |
|---|---|
| products | slug unique, name, category, enabled |
| sources | product_id nullable, kind, url, adapter, interval, enabled, trust, last_success |
| source_snapshots | source_id, final_url, retrieved_at, published_at, updated_at, hash, object_key, parser_version, http_status |
| product_versions | product_id, raw_version, normalized_version, branch, channel, release_at, evidence_id; unique product/version/channel |
| lifecycle_records | product_version/branch, phase, end_date nullable, precision, status, policy, evidence_id, verified_at; 변경 이력 보존 |
| compatibility_matrix | kubespray_version_id, component_id, version/range, relation_type(default/supported/validated), git_sha, file_path, evidence_id |
| advisories | issuer, advisory_id, CVE aliases, title, severity, CVSS vector, KEV, EPSS, published_at, revised_at, evidence_id; unique issuer/advisory_id |
| advisory_revisions | advisory_id, content_hash, previous_id, observed_at, evidence_id |
| advisory_impacts | advisory_revision_id, product_id, affected_range, fixed_versions, workaround, evidence_id |
| jobs / job_executions / job_logs | job_type, trigger, idempotency_key unique, status, progress, timestamps, parent_id, error, correlation_id |
| reports / report_revisions | kind, issue_key, revision_no, snapshot_manifest, status, author, created_at, content_hash |
| report_blocks | revision_id, block_type, position, content_json, evidence_ids, locked_fields |
| publications | report_id, revision_id, slug, published_at, html/pdf/md object keys, supersedes_id, withdrawn_at |
| ai_executions | model, prompt_version, input_hash, output, tokens, cost nullable, status |
| users / audit_logs | oidc_sub, role; actor, action, target, time, before/after metadata |

공식 URL, 정확한 원문 위치, 확인 시각을 공개 표의 각 행에 제공. 근거 없는 날짜는 null. OS는 배포판 패키지 버전 규칙 및 backport 고려. 원본 변경은 덮어쓰지 않고 revision 추가. CVE가 같아도 제조사별 권고는 별도 보존.

## REST API 초안
| Method | Path | 권한 / 의미 |
|---|---|---|
| GET | /api/v1/public/reports/{slug} | 공개 발행 스냅샷 |
| GET | /api/v1/public/{versions,lifecycle,compatibility,security,archive} | 승인된 목록, pagination/filter |
| POST | /api/v1/admin/jobs | 관리자, type/options/idempotency key, 202 job_id |
| GET | /api/v1/admin/jobs/{id} | 관리자, 상태/진행률/로그 |
| POST | /api/v1/admin/jobs/{id}/retry | 관리자, 실패 재시도 |
| GET/POST/PATCH | /api/v1/admin/sources | 관리자, 출처 관리 |
| POST | /api/v1/admin/sources/{id}/test | 관리자, 안전한 연결 테스트 |
| POST | /api/v1/admin/reports | editor, 데이터 manifest로 생성 |
| PATCH | /api/v1/admin/reports/{id}/draft | editor, revision/ETag 충돌 검사 |
| POST | /api/v1/admin/reports/{id}/regenerate | editor, block_id |
| POST | /api/v1/admin/reports/{id}/preview | editor, PDF 및 overflow |
| POST | /api/v1/admin/reports/{id}/publish | publisher, 승인 revision ID |
| GET | /api/v1/admin/publications | 관리자 이력 |

OpenAPI 자동 생성, 표준 오류 코드, 요청 검증. 작업 상태 queued/running/succeeded/partial/failed/canceled. 보고서 draft/review/approved/published/withdrawn; 공개는 immutable snapshot.

## v0.3 확장
- branding_settings / branding_revisions: company_name nullable, logo_object_key nullable, hash, created_by. publication manifest에 revision 고정.
- mail_settings: transport, host, port, tls_mode, sender, reply_to, secret_ref, enabled; recipients / recipient_groups / memberships / suppressions; mail_campaigns (publication_revision, group, approval, mode); mail_outbox / mail_attempts (campaign, recipient, stable message_id, status, retry_at, error). unique campaign/recipient.
- lifecycle_backfill_runs: product, range_start/end, source coverage, status, gaps; lifecycle_records에 actual/planned, official/calculated/unknown, edition, support conditions.
- GET/PATCH /api/v1/admin/branding; POST /api/v1/admin/branding/logo; GET/PATCH /api/v1/admin/mail/settings; POST /api/v1/admin/mail/test; GET/POST /api/v1/admin/mail/campaigns; GET /api/v1/admin/mail/campaigns/{id}; POST /api/v1/admin/jobs (type=lifecycle_backfill); GET /api/v1/public/lifecycle?status=expired&end_from=&end_to=&product=&phase= ; 수신 해지 토큰 endpoint. 관리자 RBAC 및 감사 로그 적용.
