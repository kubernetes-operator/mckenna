# EOS 공식 출처 수집

2026-11-29 사용자 결정: EOS 공식 출처는 각 OS와 Kubernetes의 공식 페이지로 한다.
구현: `backend/makenna/lifecycle/official.py` (페이지 구조는 2026-11-29 실제 페이지로 확인)

| 제품 | 공식 출처 (가져온 URL = 근거 URL) | 저장하는 항목 | 날짜 단위 |
|---|---|---|---|
| Kubernetes | https://kubernetes.io/releases/ | 버전별 End of Life (지원 중 버전 + 종료 버전 표) | 일 |
| Ubuntu | https://ubuntu.com/about/release-cycle | Standard security maintenance → 일반 지원, Expanded security maintenance(Ubuntu Pro) · Legacy add-on → 연장 지원 | **월** |
| RHEL | Red Hat 공식 lifecycle API (`access.redhat.com/product-life-cycles` 페이지의 데이터) | Full support → 일반, Maintenance support → 보안, ELS add-on → 연장 | 일 |
| Rocky Linux | https://docs.rockylinux.org/releases/ | Active Support Ends → 일반, End of Life → EOL | 일 |
| Windows Server | https://learn.microsoft.com/en-us/lifecycle/products/windows-server-<버전> (2012, 2012 R2, 2016, 2019, 2022, 2025) | Mainstream End → 일반, Extended End → 연장 | 일 |

## 원칙
- 공식 페이지에 적힌 날짜만 저장한다(`provenance=official`). 계산·추측하지 않으며, 페이지에 없는 값은 저장하지 않고 누락 사유로 보고한다.
- 날짜가 수집 시점보다 과거면 `actual`, 미래면 `planned`로 구분한다.
- Ubuntu처럼 월 단위로만 공개된 날짜는 그 달 마지막 날로 저장하고 `precision=month`로 표시한다. 화면은 `2029-05`처럼 공개된 단위만 보여 준다. CSV에도 `precision` 열이 있다.
- Windows 날짜는 Microsoft 페이지가 표시하는 시간대(America/Los_Angeles) 기준 날짜로 변환한다(페이지 원본 값은 UTC).
- 수집한 페이지 원본은 `SourceSnapshot`(sha256, 수집 시각, HTTP 상태)으로 남기고, 원본 파일은 `MAKENNA_OBJECT_DIR`에 보관한다. 모든 EOS 레코드는 이 스냅샷을 가리킨다.
- 기존 레코드는 덮어쓰지 않는다. 공식 날짜가 바뀌면 새 행을 추가하고 이전 행을 대체 표시한다. 다시 실행해도 중복되지 않는다.

## 알려진 누락 (실행할 때마다 보고서에 표시)
- RHEL 7 이하: Red Hat 공식 API에 없음(8, 9, 10만 있음) → 공식 날짜가 확인될 때까지 저장하지 않음
- Ubuntu 과거 비 LTS(interim) 버전: release-cycle 페이지에 없음
- Windows Server: LTSC만 수집(Annual Channel, ESU 제외)

## 안전장치
- https만 허용하고, 위 5개 호스트만 접속할 수 있다. 리다이렉트는 최대 3번까지 따라가며 이동할 때마다 다시 검사한다(SSRF 방지).
- 시간 제한 20초, 응답 5MB 제한. 실패하면 반복 재시도하지 않고 그 출처만 실패로 보고한다(`partial`/`failed`).
- 페이지 구조가 바뀌어 예상한 표나 열이 없으면 추측하지 않고 오류(`SourceFormatError`)로 보고한다.
- 외부 조회는 `MAKENNA_LIFECYCLE_SOURCES`로 켠다. `scripts/init_env.py` 기본값은 `all`이고, 코드 기본값은 꺼짐(테스트 중 외부 접속 방지).

## 실행
- 화면: 관리자 > EOS / Lifecycle > `Backfill 실행` (제품 칸을 비우면 전체 대상)
- 정기 점검(예: 주 1회 cron):
  ```bash
  cd /ai/mckenna && set -a && . ./.env && set +a
  PYTHONPATH=backend .venv/bin/python -m makenna.lifecycle.official            # 결과 요약 출력
  ```
- 실제 공식 사이트로 파서 점검(선택): `MAKENNA_LIVE_SOURCES=1 .venv/bin/python -m pytest -q tests/integration/test_official_backfill.py -k live`
