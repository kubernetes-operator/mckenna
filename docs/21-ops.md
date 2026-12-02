# 운영 안정화 (로드맵 7단계)

## PDF 발행
- API 이미지에 headless Chromium + 한글 글꼴(Noto CJK)을 넣었다(`MAKENNA_CHROMIUM=/usr/bin/chromium`). 발행 시 PDF를 만들고 **A4 1장이 아니면 발행 차단**.
- 컨테이너(비root)에서 확인: 1쪽, Noto 글꼴 포함. 이미지 크기 약 1.56GB(Chromium 포함), api 메모리 한도 1.5Gi.

## 백업 · 복구
- CronJob `db-backup` 매일 03:30 KST → PVC `mckenna-backup`(5Gi): `makenna-<KST 시각>.dump`(pg_dump -Fc), `appdata-<시각>.tgz`(계정 파일·로고·원본). 최근 14개씩 보관(이 작업이 만든 오래된 파일만 삭제).
- 백업 파일에는 계정 해시와 수신자 정보가 들어 있다. PVC 접근 권한을 제한한다. 클러스터 Velero가 있으면 이 PVC를 백업 대상에 포함하는 것을 권장.
- 복구(승인 후, 데이터를 덮어씀):
  ```bash
  kubectl -n mckenna scale deploy/api --replicas=0
  kubectl -n mckenna run restore --rm -it --image=postgres:17-alpine --overrides='<backup PVC 마운트 spec>' -- \
    sh -c 'PGPASSWORD=... pg_restore -h postgres -U makenna -d makenna --clean --if-exists /backup/makenna-<시각>.dump'
  kubectl -n mckenna scale deploy/api --replicas=1
  ```
  Docker Compose: `docs/14-deploy.md` 백업/복원.

## 모니터링 · 알림
- `GET /metrics`(클러스터 내부 전용, 웹 프록시는 `/api/*`만 전달): `makenna_job_last_success_timestamp_seconds{job}`, `makenna_job_last_run_failed{job}`, `makenna_pending_approvals{kind}`, `makenna_advisories{priority}`, `makenna_security_watch_enabled`.
- ServiceMonitor `mckenna-api`(label `release: prometheus-stack`) → 클러스터 Prometheus가 1분마다 수집. 알림 규칙 예: `time() - makenna_job_last_success_timestamp_seconds > 129600`(36시간), `makenna_job_last_run_failed == 1`.
- 관리자 대시보드 "확인 필요"에 **정기 수집 지연**(마지막 성공이 36시간 넘음 또는 성공 기록 없음) 표시.
- 메일 알림은 실제 MTA 결정 후(docs/11).

## 알림 (앱 내)
- 대시보드 "알림": 신규·변경 P0/P1 보안 권고(긴급), 수집 실패(확인 필요), 주간 초안 생성(안내). `모두 확인`/개별 `확인`. DB 0011 `notifications`.
