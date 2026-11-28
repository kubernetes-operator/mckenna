# Alembic migrations

| Revision | 내용 |
|---|---|
| `0001_core_baseline` | v0.3 기능이 참조하는 최소 핵심 스키마 (users, audit_logs, products, sources, source_snapshots, product_versions, lifecycle_records, reports, report_revisions, publications) |
| `0002_v03_branding_mail_lifecycle` | 회사 정보 revision, 메일 설정/수신자/그룹/suppression/캠페인/outbox/시도, EOS backfill run, lifecycle 확장 컬럼, PostgreSQL lifecycle 삭제 금지 trigger |

```bash
cd /ai/mckenna
DATABASE_URL=postgresql+psycopg://... .venv/bin/alembic upgrade head   # 적용
.venv/bin/alembic upgrade head --sql                                    # 운영 적용 전 SQL 검토
```
downgrade는 데이터 삭제를 수반하므로 `MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` 없이는 거부된다. 운영 DB 적용은 백업 후 승인을 받아 진행한다. 상세 계획: `docs/09-v03-impact-migration-test-plan.md`.
