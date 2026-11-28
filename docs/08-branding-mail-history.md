# v0.3 추가 요구사항: 회사 정보, Sendmail, 과거 EOS

## 회사 정보
- 관리자 설정에서 회사명과 로고 각각 선택 입력. 모두 비어 있으면 기존 v0.2 헤더 그대로 유지. 회사명만/로고만도 허용. 제품명은 별도 유지.
- 주간/긴급 HTML, PDF, 메일 템플릿에 동일 적용. 공개 포털에는 설정에 따라 노출 가능. 발행 시 이름/로고 object key와 hash를 revision에 고정하여 과거 발행본 불변 유지.
- PNG/JPEG/WebP, 최대 2MB, 실제 이미지 decode 및 크기 검증, 안전한 재인코딩; SVG/HTML 금지. A4 한 장 검사 포함. 로고 삭제는 신규 발행에만 반영.

## Sendmail / SMTP
- 기본 SMTP relay 방식: Kubernetes worker -> 외부 Sendmail MTA (SMTP submission), 인증/TLS 정책은 관리자 설정. 대안은 단일 서버의 로컬 sendmail 호환 바이너리 (고정 argv, shell 없이 stdin MIME, 실행 timeout). Kubernetes에 MTA 설치 강제하지 않음.
- 수집/초안 -> 승인/공개 -> 발송 요청 -> outbox -> mail worker -> relay -> 수신자. 발송 실패는 발행을 취소하지 않음. 자동 발송 기본 OFF, 수동 발송은 publisher 권한 및 대상/건수 확인 필요. 주간/긴급 그룹 별도. 테스트 메일 별도, 기본 mock. 실제 발송 전 승인 필요.
- 발신명/주소, Reply-To, relay host/port, TLS 검증, auth secret reference, HTML + text/plain, 공개 URL, PDF 첨부 선택, 로고 CID 또는 안전한 공개 이미지 URL. CRLF/header injection 방지. 비밀번호는 Secret, 로그/공개 API에 노출 금지. TLS 검증 실패 시 평문 fallback 금지.
- 수신자 등록/CSV import, 그룹, 동의/해지 상태, 중복 제거, 개별 envelope 전송(주소 노출 방지), 공개 구독 해지 토큰 및 suppression. SPF/DKIM/DMARC는 발신 도메인 및 MTA 운영에서 검증.
- 발행 revision + recipient + campaign unique, transactional outbox, 안정적 Message-ID, 일시 실패 backoff/횟수 제한, 영구 실패 기록, 전송 결과 불명 시 자동 재전송 금지 및 수동 확인. SMTP accepted는 수신 완료가 아님. bounce/DSN 수집 가능 시 별도 상태.
- 발송 이력: 요청자, 발행 revision, 대상 그룹, 대상 수, queued/sending/accepted/failed/unknown/suppressed/bounced, 시각, 오류, retry. 수신 정보 관리자 전용. 발송률 제한 및 큐 모니터링.

## EOS 역사 데이터
- 최초 수집 시 기준일에서 달력 기준 5년 이전부터 현재까지 지원 종료된 제품/버전/지원 단계 수집 (2026-11-28 기준 2021-11-28 이후). 지원 중/예정/미확인도 별도 유지. 5년은 검색 기본 범위이며 삭제 정책 아님; 확보한 과거 정보 보존. 범위 설정 및 수동 backfill 지원.
- 현재 릴리스 목록뿐 아니라 공식 archived release notes, lifecycle 표, vendor security maintenance policy, 공식 Git tag 및 보관 문서 조사. 실제 종료일/예정일/관측일 구분, EOS/EOL/일반/보안/연장 지원 별도 행. 배포판과 에디션, 지원 계약 조건도 구분. 정책 계산값은 calculated 표시 및 근거 보존; 공식 날짜 미확인 시 Unknown. 과거 문서 부재를 EOS로 해석하지 않음.
- 최초 backfill job 및 주간 incremental reconciliation; 변경/철회 이력 보존. 제품별 수집 범위, 마지막 검증, 누락 및 실패 공개 가능한 지표 제공. 기본 5년 범위 및 사용자 지정 연도/제품/지원 단계/상태 필터, 종료 날짜 내림차순, 공식 원문 링크, CSV 동일 필터 적용. 과거 5년 전부 확인 가능하다고 보장하지 않음.

## 검증 기준
- 회사명/로고 없음, 각각 단독 및 동시 설정, 삭제, 과거 발행본 불변, HTML/PDF/email 일치, 한 페이지 PDF.
- mock SMTP 및 로컬 sendmail fixture, TLS 실패, 일시/영구 실패, 중복 요청, 불명 결과, 수신 해지, 비인가 요청 거부; 실제 외부 메일 없이 테스트.
- 5년 경계 포함/제외, 윤년, 단계별 EOS, Unknown, 계산/공식 구분, 출처 변경, backfill 재실행, 필터/CSV 일치. 실제 공식 사이트 검증은 별도 opt-in.
