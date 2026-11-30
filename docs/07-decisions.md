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

## 2026-11-29 사용자 결정
- 프로젝트 경로는 `/ai/mckenna`로 통일한다(위 v0.2 승인 기록의 `/ai/makenna` 표기를 대체). Python 패키지명 `makenna`는 코드 식별자로 유지.
- 관리자 인증은 OIDC 대신 파일 기반 로그인(file login)으로 한다. 사용자 파일과 비밀번호 해시는 운영자가 직접 생성하며, 에이전트는 계정·비밀번호 값을 만들거나 저장하지 않는다.
- Sendmail은 아직 서버에 없음. 연동 가능한 상태(설정·사전 점검·문서)까지만 준비하고 실제 발송은 하지 않는다.
- feature 브랜치 PR은 에이전트가 `main`에 자동 머지한다(merge commit). force push, 태그, release 브랜치는 기존대로 승인 필요.

## 2026-11-29 화면 비교 결과 반영
- 목업 대비 스크린샷 비교(`scripts/visual_compare.py`)에서 발견: 제목 위 `PLAYCE / 제목` eyebrow 누락 → 목업 `heading()`과 동일하게 추가.
- 목업 CSS `main{margin:auto}`가 관리자 grid 안에서 세로 중앙 정렬까지 일으켜, 내용이 짧은 관리자 화면에서 본문이 화면 중간으로 내려감(목업은 데모 내용이 길어 드러나지 않음). `globals.css`(목업 원본 CSS)는 그대로 두고 `app/overrides.css`에서 관리자 본문만 위쪽 정렬로 보정.
- 의도된 차이(유지): 상단 버튼 `관리자 데모` → `관리자`, 관리자 상단 문구의 `인증 화면 모의 전환` 제거(실제 로그인 사용), 목업의 `UI PROTOTYPE` 안내 배너 미표시.

## 2026-11-29 클라이언트 IP 신뢰 정책
- Next.js rewrite 프록시는 `X-Forwarded-For`를 추가하지 않고 클라이언트 값을 통과시킴(실측). 기본값은 이 헤더를 신뢰하지 않음(`MAKENNA_TRUSTED_PROXIES` 비어 있음).
- 실제 클라이언트 IP를 알 수 없는 프록시 경유 요청은 IP 기준 제한을 적용하지 않고 아이디 기준 로그인 제한만 적용. 운영 요청 제한은 Ingress/앞단 프록시에서도 거는 것을 권장.

## 2026-11-29 최초 관리자 · 환경 변수 구성
- 사용자 요청: 기본 계정 `admin` / `password`로 시작해 첫 접속 때 변경, 다른 계정은 사용자가 나중에 직접 추가.
- 조직 규칙(자격 증명 생성 금지)과 보안상 기본 비밀번호를 코드나 저장소에 넣지 않는다. 대신 `init-admin` 명령이 운영자가 터미널에서 입력한 임시 비밀번호(8자 이상, `password` 가능)로 `must_change` 계정을 만든다.
- `must_change` 계정은 비밀번호를 바꾸기 전까지 인증 API 외 전부 403(서버 강제). 화면은 비밀번호 변경 페이지로 강제 이동.
- 비밀번호 변경은 API가 계정 파일을 원자적으로 다시 씀(파일 로그인 유지, 단일 API 프로세스 기준). 새 비밀번호 12자 이상·흔한 비밀번호 금지.
- 환경 변수: `scripts/init_env.py`가 기본 구성(SQLite, 메일 OFF·mock, 자동 공개 OFF)과 무작위 비밀값으로 `.env`(600)를 생성. 운영자가 직접 실행하며 값은 출력하지 않음. `.env.example`은 변경하지 않음(`--template`로 같은 내용 확인 가능).

## 2026-11-29 EOS 공식 출처
- 사용자 결정: EOS 공식 출처는 각 OS와 Kubernetes의 공식 페이지. 대상은 `config/sources.yaml`의 lifecycle 항목인 Kubernetes, Ubuntu, RHEL, Rocky Linux, Windows Server.
- RHEL은 공식 lifecycle 페이지가 화면 생성에 쓰는 Red Hat 공식 API(JSON)를 사용한다. Rocky의 기존 wiki 주소는 404여서 docs.rockylinux.org/releases로 바꿨다.
- 단계 대응: 일반 지원 종료=`general`, 보안 유지보수 종료=`security`, 유료/추가 연장=`extended`(edition에 Ubuntu Pro·ELS add-on 등 표기), 프로젝트 지원 종료=`eol`. 공급사 원래 명칭은 `support_conditions`에 그대로 둔다.
- 월 단위 공식 날짜는 그 달 마지막 날 + `precision=month`로 저장하고 화면에는 월까지만 표시한다.
- 공식 출처에 없는 버전(RHEL 7, 과거 Ubuntu interim)은 만들지 않고 매 실행 보고서에 누락으로 남긴다.
- 업로드 로고와 원본 스냅샷이 재시작하면 사라지던 문제(메모리 저장소) → `MAKENNA_OBJECT_DIR` 로컬 저장소 추가(S3 연결 전까지).

## 2026-11-29 EOS 출처 이용약관 검토 · RHEL 7 제외
- 사용자 결정: RHEL 7은 수집하지 않는다(누락 보고에서도 제외).
- 약관 원문 확인 결과 Kubernetes(CC BY 4.0)·Rocky(CC BY-SA 4.0)만 기본 사용. Ubuntu(개인·교육·비상업 한정)·Microsoft(개인·비상업 한정)는 법무 확인 전까지 기본 꺼짐. Red Hat은 약관 4(e)가 robot/spider 등 자동 수집을 금지하므로 자동 수집 기본 꺼짐.
- 비공개 라이선스 출처는 원본 사본을 보관하지 않고 URL·hash·시각만 남긴다. CC 출처는 공개 화면에 라이선스 표시.

## 2026-11-29 RHEL 직접 입력 · 최종 확인일 표시
- 사용자 결정: RHEL은 직접 입력 화면으로 관리. EOS 표에 최종 확인일과 확인 페이지 링크를 표시.
- DB 0003: `lifecycle_records.entry_method`(auto|manual), `entered_by` 추가(추가만, 기존 행은 auto). 다운그레이드는 기존과 같이 `MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` 필요.
- 재확인은 새 행을 만들지 않고 최종 확인일만 앞으로 갱신(append-only 원칙 유지, 기존 자동 수집의 재확인과 같은 방식).

## 2026-11-30 Ubuntu 자동 수집 · Windows Server 직접 입력 · EOS 공개 승인
- 사용자 결정: Ubuntu는 자동 수집한다. Windows Server는 자동 수집하지 않는다(RHEL과 같이 직접 입력). 공개 EOS는 관리자 화면에서 승인한 것만 표시한다.
- Ubuntu는 Canonical 약관상 원본 페이지 사본을 보관하지 않는다(URL·hash·시각만, 기존 방식 유지).
- RHEL·Windows 자동 수집 코드는 남겨 두지 않고 제거했다(실수로 켜지는 것 방지). 설정에 적으면 시작 시 오류.
- 승인 단위는 EOS 기록 1건(제품·버전·단계별 최신 기록). 새 기록은 승인 대기로 시작하고, 승인 전까지 이전 승인 기록이 공개된다. 재확인(최종 확인일 갱신)은 재승인 불필요.
- 승인 취소(공개 중지)는 2026-11-30 후속 요청으로 추가(아래).

## 2026-11-30 공개 취소 · 확인 방법 · 컨테이너 배포 준비
- 사용자 요청: 공개 취소 추가, 확인 방법 정리, 모두 git에 저장, 다른 곳에서도 배포할 수 있게 준비.
- 공개 취소 단위는 키(제품·버전·단계). 최신 기록만 숨기면 이전 승인 날짜가 다시 공개되므로, 그 키의 승인 기록 전체에 `unpublished_at`을 표시한다. 다시 승인하면 최신 기록만 공개. 기록·승인 이력은 지우지 않음(DB 0005, 추가만).
- 배포 방식: Docker 이미지(API·웹) + Docker Compose(PostgreSQL 포함). Kubernetes/Helm은 이후(랩 설치는 승인 필요).
- 컨테이너용 `.env`는 운영자가 `scripts/init_env.py --docker`로 생성(에이전트는 실제 `.env`를 만들지 않음). 쿠키 Secure 기본 true, 웹은 기본 127.0.0.1에만 공개, API는 외부 포트 없음.
- 레지스트리 push는 외부 시스템 쓰기라 승인 후 운영자가 실행. 문서: docs/14-deploy.md.

## 2026-11-30 배포 위치: Kubernetes + Argo CD
- 사용자 요청: Kubernetes(Argo CD) 또는 Linux 서버 중 적절한 곳에 배포해 직접 확인.
- 결정: 클러스터의 다른 앱과 같은 방식으로 Kubernetes에 배포(GitHub `deploy/k8s` → Argo CD 자동 동기화, 사내 레지스트리 `registry.local.cloud:5000/mckenna`, NFS PVC, 공용 Gateway HTTPRoute). Helm 대신 kustomize(다른 앱과 동일한 평문 manifest 방식). Linux 서버용은 docs/14 Compose.
- 비밀값은 git·Argo CD에 넣지 않고 운영자가 `create-secret.sh`로 Secret 생성. 이미지 푸시·Application 등록은 승인 후. 공개 호스트(DNS·공용 인증서)는 담당자 결정, 그 전에는 port-forward로 확인.

## 2026-11-30 로그인 잠금 시간 표시
- 사용자 요청: 비밀번호를 여러 번 틀려 잠겼을 때 얼마나 기다려야 하는지 알 수 없음 → 표시하거나 기능 제거.
- 결정: 잠금은 유지(무차별 대입 방지)하고 남은 시간을 표시. 서버가 정확한 남은 초를 계산해 429에 담고, 화면은 카운트다운하며 버튼을 잠근다. 로그인 화면에 "15분 안에 5번 틀리면 잠김" 안내.

## 2026-11-30 비밀번호 최소 길이 8자
- 사용자 결정: 12자는 너무 길어 8자 이상으로 변경. 흔한 비밀번호(`password` 등)·아이디 포함·같은 문자 반복 금지, 현재와 다른 비밀번호, 로그인 잠금(15분 내 5회)은 유지.

## 2026-11-30 정기 자동 수집 + 수동 수집
- 사용자 요청: 정기 자동 수집과 함께 버튼으로 수동 수집도 가능해야 함(긴급 보안 이슈 대응).
- 결정: Kubernetes CronJob(매일 06:00 KST)으로 정기 수집, 관리자 > 작업 관리에 `지금 수집` 버튼과 정기·수동 통합 수집 이력. 수집 결과는 기존과 같이 승인 후 공개.
- 보안 권고 수집은 아직 없음(로드맵 4단계). 구현 시 같은 작업 관리 화면의 정기·수동 수집에 추가한다.

## 2026-11-30 로드맵 진행 방식 (/loop 모든 페이즈)
- 사용자 요청: 모든 페이즈를 구축해서 보여 달라. 순서: 2단계 버전 추적 → 출처 관리·대시보드 → 4단계 보안 권고(사용자가 긴급 보안 대응을 강조) → 3단계 Kubespray 호환성 → 6단계 리포트/발행/공개 포털 → 5단계 AI 초안(mock 기본) → 7단계 운영.
- 각 단계는 테스트 후 main에 머지하고, 운영 반영(이미지 푸시·클러스터 설정 변경)은 승인 후 묶어서 진행한다.
- 버전 출처는 공식 GitHub 릴리스 API. 공개는 승인 후(자동 공개 OFF). 응답 원문은 보관하지 않고 hash만.
