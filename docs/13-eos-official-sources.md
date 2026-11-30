# EOS 공식 출처 수집

2026-11-29 사용자 결정: EOS 공식 출처는 각 OS와 Kubernetes의 공식 페이지로 한다.
2026-11-30 사용자 결정: **자동 수집은 Kubernetes · Rocky · Ubuntu**. RHEL과 Windows Server는 자동 수집하지 않고 관리자 화면에서 직접 입력한다. 공개 EOS 화면은 **관리자 승인 후**에만 표시한다.
구현: `backend/makenna/lifecycle/official.py` (페이지 구조는 2026-11-29 실제 페이지로 확인)

| 제품 | 공식 출처 (가져온 URL = 근거 URL) | 저장하는 항목 | 날짜 단위 |
|---|---|---|---|
| Kubernetes | https://kubernetes.io/releases/ | 버전별 End of Life (지원 중 버전 + 종료 버전 표) | 일 |
| Ubuntu | https://ubuntu.com/about/release-cycle | Standard security maintenance → 일반 지원, Expanded security maintenance(Ubuntu Pro) · Legacy add-on → 연장 지원 | **월** |
| Rocky Linux | https://docs.rockylinux.org/releases/ | Active Support Ends → 일반, End of Life → EOL | 일 |

RHEL · Windows Server: 자동 수집 코드 없음(접속 허용 호스트에서도 제외). 아래 "직접 입력"으로 관리한다.

## 이용약관 검토 (2026-11-29, 약관 원문 확인 · 법률 자문 아님)
| 출처 | 약관 | 핵심 문구 | 기본 설정 |
|---|---|---|---|
| Kubernetes | LF Projects Terms of Use (https://lfprojects.org/policies/terms-of-use/) | 사이트 콘텐츠는 CC BY 4.0. 자동 수집 금지 조항 없음 | **사용**(출처 표시) |
| Rocky Linux | https://rockylinux.org/licensing, 문서 저장소 rocky-linux/documentation | 웹사이트·문서 CC BY-SA 4.0 | **사용**(출처 표시) |
| Ubuntu | Canonical 약관 (https://ubuntu.com/legal/terms) | "display, download and print pages ... for personal, education and non-commercial use only" | **사용** (2026-11-30 사용자 결정, 원본 사본 미보관) |
| Windows Server | Microsoft Terms of Use (https://learn.microsoft.com/en-us/legal/termsofuse) | "Personal and Non-Commercial Use Limitation" — 정보의 복제·게시 등 금지(개인·비상업 제외) | 자동 수집 안 함 · 직접 입력 (2026-11-30 사용자 결정) |
| RHEL | Red Hat Terms of Use 4(e) (https://www.redhat.com/en/about/terms-use, access.redhat.com 하단에서 연결, 2023-03-20 개정) | 사이트에서 "robot, spider, or site/search retrieval application" 사용 금지 | 자동 수집 안 함 · 직접 입력 |

반영 내용
- `MAKENNA_LIFECYCLE_SOURCES=all`은 Kubernetes·Rocky·Ubuntu를 켠다. `rhel`, `windows-server`를 적으면 시작할 때 오류로 거부한다(직접 입력 전용).
- 원본 페이지 사본은 공개 라이선스 출처(Kubernetes·Rocky)만 보관한다. Ubuntu는 URL·sha256·수집 시각만 남긴다(같은 URL을 다시 열어 확인 가능).
- 공개 EOS 화면 아래에 CC 라이선스 출처를 표시한다(CC BY / CC BY-SA 표시 의무).
- 사실(날짜) 자체의 저작권 여부, 상업 뉴스레터 게재 가능 여부, 각 사 상표 사용은 회사 법무 판단 사항이다. RHEL·Windows Server는 담당자가 공식 페이지를 보고 직접 입력한다.

## 원칙
- 공식 페이지에 적힌 날짜만 저장한다(`provenance=official`). 계산·추측하지 않으며, 페이지에 없는 값은 저장하지 않고 누락 사유로 보고한다.
- 날짜가 수집 시점보다 과거면 `actual`, 미래면 `planned`로 구분한다.
- Ubuntu처럼 월 단위로만 공개된 날짜는 그 달 마지막 날로 저장하고 `precision=month`로 표시한다. 화면은 `2029-05`처럼 공개된 단위만 보여 준다. CSV에도 `precision` 열이 있다.
- Windows Server 날짜는 직접 입력할 때 Microsoft 페이지 화면에 보이는 날짜 그대로 입력한다.
- 수집한 페이지는 `SourceSnapshot`(sha256, 수집 시각, HTTP 상태)으로 남기고 모든 EOS 레코드가 이를 가리킨다. 원본 파일은 공개 라이선스 출처만 `MAKENNA_OBJECT_DIR`에 보관한다(위 약관 검토).
- 기존 레코드는 덮어쓰지 않는다. 공식 날짜가 바뀌면 새 행을 추가하고 이전 행을 대체 표시한다. 다시 실행해도 중복되지 않는다.

## 알려진 누락 (실행할 때마다 보고서에 표시)
- (대상 제외) RHEL 7 이하: 2026-11-29 사용자 결정으로 수집하지 않음
- Ubuntu 과거 비 LTS(interim) 버전: release-cycle 페이지에 없음

## 안전장치
- https만 허용하고, 위 3개 호스트(kubernetes.io, ubuntu.com, docs.rockylinux.org)만 접속할 수 있다. 리다이렉트는 최대 3번까지 따라가며 이동할 때마다 다시 검사한다(SSRF 방지).
- 시간 제한 20초, 응답 5MB 제한. 실패하면 반복 재시도하지 않고 그 출처만 실패로 보고한다(`partial`/`failed`).
- 페이지 구조가 바뀌어 예상한 표나 열이 없으면 추측하지 않고 오류(`SourceFormatError`)로 보고한다.
- 외부 조회는 `MAKENNA_LIFECYCLE_SOURCES`로 켠다. `scripts/init_env.py` 기본값은 `kubernetes,rocky,ubuntu`, 코드 기본값은 꺼짐(테스트 중 외부 접속 방지).

## 실행
- **정기 자동 수집**(2026-11-30): Kubernetes CronJob `collector`가 매일 06:00(KST)에 실행(`deploy/k8s/collector.yaml`, `--triggered-by scheduler`). Docker Compose 서버는 호스트 cron으로 `docker compose -f compose.app.yaml run --rm api python -m makenna.lifecycle.official --triggered-by scheduler`.
- **지금 수집**(수동, 긴급용): 관리자 > 작업 관리 > `전체 지금 수집` 또는 제품 선택 후 실행. 정기·수동 실행 모두 같은 화면 `수집 이력`에 남는다(방식·실행자·제품별 결과).
- 화면: 관리자 > EOS / Lifecycle > `Backfill 실행` (기간 지정 수집, 제품 칸을 비우면 전체 대상)
- 정기 점검(예: 주 1회 cron):
  ```bash
  cd /ai/mckenna && set -a && . ./.env && set +a
  PYTHONPATH=backend .venv/bin/python -m makenna.lifecycle.official            # 결과 요약 출력
  ```
- 실제 공식 사이트로 파서 점검(선택): `MAKENNA_LIVE_SOURCES=1 .venv/bin/python -m pytest -q tests/integration/test_official_backfill.py -k live`

## 직접 입력 (RHEL · Windows Server) — 2026-11-29/30 사용자 결정
- 화면: 관리자 > EOS / Lifecycle > `공식 날짜 직접 입력` (admin 권한). `확인 페이지 열기`로 공식 페이지를 열어 날짜를 확인한 뒤 버전·지원 단계·종료일·최종 확인일을 입력한다.
  RHEL 확인 페이지: https://access.redhat.com/product-life-cycles/?product=Red%20Hat%20Enterprise%20Linux
  Windows Server 확인 페이지: https://learn.microsoft.com/en-us/lifecycle/products/?terms=windows%20server
- 확인 페이지 URL은 제품별 공식 호스트만 허용(RHEL: access.redhat.com, docs.redhat.com, www.redhat.com / Windows Server: learn.microsoft.com), https만.
- 저장 결과: `provenance=official`, `entry_method=manual`, 입력자(`entered_by`, 공개 API에는 노출 안 함), 감사 로그 `lifecycle.manual_entry`.
- 같은 값을 다시 저장하면 새 행 없이 **최종 확인일만 갱신**(과거 날짜로 되돌리지 않음). 날짜가 바뀌면 새 행을 추가하고 이전 기록은 보존.
- 최종 확인일은 미래일 수 없고, 오늘이면 저장 시각, 과거 날짜면 그날 00:00(KST)로 기록한다.
- API: `GET /api/v1/admin/lifecycle/manual`(제품별 확인 페이지·허용 호스트), `POST /api/v1/admin/lifecycle/manual`.

## 화면 표시
- EOS 표 열: 제품 · 버전 · 지원 단계 · 지원 종료일 · 상태 · 근거 구분(공식/계산 + 자동 수집/직접 입력) · **최종 확인일**(KST 날짜) · **확인 페이지**(공식 페이지 링크).
- CSV에도 `entry_method`, `verified_at` 열이 있다.

## 공개 승인 — 2026-11-30 사용자 결정
- 자동 수집이든 직접 입력이든 새로 저장된 기록은 **승인 대기**다. 공개 EOS 화면·공개 API·공개 CSV에는 승인된 기록만 나온다(자동 공개 OFF).
- 화면: 관리자 > EOS / Lifecycle 표의 `공개 상태` 열(공개 중 / 승인 대기). 체크 후 `선택 승인`, 또는 `이 목록의 대기 항목 모두 승인`(현재 필터에 보이는 대기 항목만). admin 권한.
- 날짜가 바뀌어 새 기록이 생기면 다시 승인할 때까지 **이전에 승인한 날짜가 계속 공개**된다. 관리자 표에 `현재 공개: <날짜>`로 함께 보인다.
- 같은 값을 다시 확인한 경우(최종 확인일만 갱신)는 다시 승인할 필요가 없다.
- 최신이 아닌(대체된) 기록은 승인할 수 없다. 승인자·시각은 `approved_by`/`approved_at`에 남고(공개 API에는 노출 안 함), 감사 로그 `lifecycle.approve`.
- **공개 취소**(2026-11-30): 표에서 선택 → `선택 공개 취소`(확인 창). 그 제품·버전·단계는 공개 화면·API·CSV에서 사라지고, 이전에 승인한 날짜도 다시 나오지 않는다. 기록은 지우지 않으며 상태는 `공개 취소됨`. 다시 `승인`하면 최신 기록이 공개된다. 감사 로그 `lifecycle.unpublish`(사유 선택 입력 가능).
- DB: 마이그레이션 `0004_lifecycle_approval`, `0005_lifecycle_unpublish`(열 추가만). 기존 기록은 승인 대기로 시작한다.
- API: `GET /api/v1/admin/lifecycle`(공개 API와 같은 필터 + 승인 상태, CSV 가능), `POST /api/v1/admin/lifecycle/approve` `{ids: [...]}`, `POST /api/v1/admin/lifecycle/unpublish` `{ids: [...], reason?}`.
