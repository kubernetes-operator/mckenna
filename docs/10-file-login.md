# 관리자 파일 로그인 운영 가이드

2026-11-29 사용자 결정으로 관리자 인증은 OIDC 대신 파일 기반 로그인을 사용한다.
계정 파일과 비밀번호는 운영자가 직접 만든다. 에이전트는 계정·비밀번호·비밀값을 만들거나 저장하지 않는다.

## 1. 계정 파일 만들기
처음에는 `docs/12-local-setup.md`의 `init-admin` 명령으로 `admin` 계정(최초 로그인 시 변경 필수)을 만든다.
계정을 더 추가할 때:
```bash
cd /ai/mckenna
# 비밀번호는 터미널에서만 입력받으며 화면·로그에 남지 않는다 (12자 이상)
PYTHONPATH=backend .venv/bin/python -m makenna.auth_file hash <아이디> admin >> /안전한/경로/users
chmod 600 /안전한/경로/users
PYTHONPATH=backend .venv/bin/python -m makenna.auth_file check /안전한/경로/users   # 아이디·역할만 출력
```
- 한 줄 형식: `아이디:역할:scrypt$...[:must_change]` (역할: `viewer` < `editor` < `publisher` < `admin`)
- `--must-change`를 붙이면 8자 이상 임시 비밀번호를 허용하고, 그 계정은 첫 로그인에서 비밀번호를 바꾸기 전까지 `/auth/me`·`/auth/logout`·`/auth/password` 외에는 403
- 로그인한 사용자는 화면 상단 `비밀번호 변경`에서 직접 바꿀 수 있다(API `POST /api/v1/auth/password`, CSRF 필요, 실패 5회/15분 제한). API 프로세스에 계정 파일 디렉터리 쓰기 권한이 필요
- 아이디는 영문 소문자·숫자·`.` `_` `-`, 로그인 시 대소문자 구분 없음
- 파일이 그룹/기타 사용자에게 쓰기 가능하면 전체 로그인을 거부한다(fail closed)
- 파일 변경은 재시작 없이 즉시 반영된다. 계정 삭제·역할 변경·비밀번호 변경 시 기존 세션도 즉시 무효

## 2. 환경 변수 (운영자가 직접 설정)
| 변수 | 설명 |
|---|---|
| `MAKENNA_USERS_FILE` | 계정 파일 절대 경로 (미설정 시 로그인 503) |
| `MAKENNA_SESSION_SECRET` | 세션 서명 비밀값, 32바이트 이상 (예: `openssl rand -hex 32` 결과를 Secret으로 주입) |
| `MAKENNA_SESSION_TTL_SECONDS` | 세션 유효 시간, 기본 28800(8시간) |
| `MAKENNA_COOKIE_SECURE` | 기본 `true`. HTTPS 없는 로컬 개발에서만 `false` |

## 3. 보안 동작
- 세션: HttpOnly · SameSite=Strict · Secure 쿠키, HMAC 서명, 만료 포함
- CSRF: 변경 요청(POST/PATCH/DELETE)은 `X-CSRF-Token` 헤더 필수(세션에 묶인 토큰)
- 비밀번호: scrypt(N=2^15, r=8, p=1) + 사용자별 salt, 존재하지 않는 아이디도 같은 계산을 수행해 응답 시간 차이 최소화
- 로그인 실패: 아이디별(항상)·IP별(실제 클라이언트 IP를 알 때만) 15분 내 5회 실패 시 429. 응답에 남은 잠금 시간(`Retry-After` 헤더, `detail.retry_after` 초)을 넣고 로그인 화면이 "N분 M초 뒤에 다시 시도"로 표시하며 그동안 버튼을 잠근다(2026-11-30 사용자 요청). 15분 창은 밀려가는 방식이라 가장 오래된 실패가 15분 지나면 풀린다. 잠긴 동안의 시도는 횟수에 넣지 않는다. 급히 풀려면 api Pod/프로세스 재시작(메모리 카운터 초기화). **API 프로세스 단위 메모리 카운터**이므로 여러 프로세스로 운영하면 Redis 기반으로 바꿔야 한다
- 클라이언트 IP: Next.js 프록시는 `X-Forwarded-For`를 추가하지 않고 클라이언트가 보낸 값을 그대로 넘긴다(2026-11-29 실측). 그래서 기본값은 이 헤더를 믿지 않으며, Next.js를 거친 요청은 IP 기준 제한을 건너뛴다(한 사람이 모두를 잠그는 것 방지).
  앞단 프록시/Ingress가 `X-Forwarded-For`를 덮어쓰도록 설정한 경우에만 `MAKENNA_TRUSTED_PROXIES`에 그 프록시와 Next.js 주소를 넣는다(예: `127.0.0.1,10.0.0.0/8`)
- 일반 API 요청 제한: `MAKENNA_API_RATE_PER_MINUTE`(기본 600, 0이면 끔), IP를 알 수 있을 때만 적용. 운영에서는 Ingress에서도 제한을 거는 것을 권장
- 감사 로그: `auth.login`, `auth.login_failed`, `auth.logout`, `auth.password_changed` (비밀번호는 기록하지 않음)
- 한계: 세션은 서버 저장소가 없는 서명 쿠키라 로그아웃 후에도 탈취된 쿠키는 만료 전까지 유효하다. 즉시 차단이 필요하면 해당 계정의 비밀번호를 바꾸거나 계정을 삭제한다
