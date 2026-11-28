# Next.js UI (v0.3 screens)

승인 목업 v0.2의 CSS를 그대로 사용(`app/globals.css`, 변경 금지)하고 v0.3 목업 기준 화면을 추가한다.

| 경로 | 내용 |
|---|---|
| `/lifecycle` | 공개 EOS/Lifecycle: 상태 필터(목업 v0.3 4종) + 사용자 지정 종료일 범위, 종료일 내림차순, 공식 원문 링크·확인 시각, 동일 필터 CSV |
| `/admin/branding` | 회사명/로고 선택 등록, 로고 삭제, 초기화, 발행 헤더 미리보기 (미입력 시 v0.2 헤더) |
| `/admin/mail` | 전송 설정(기본 모의), 자동 발송 OFF 표시, 수신 그룹/CSV 등록, 발송 이력·상세·승인·실패 재처리 |
| `/admin/lifecycle` | 과거 EOS backfill 실행 및 coverage/gap 표시 + Lifecycle 검색 |
| 기타 메뉴 | v0.2 메뉴 구조 유지용 자리 화면 (이후 Phase에서 구현) |

```bash
npm ci
npm run typecheck && npm test
MAKENNA_API_ORIGIN=http://127.0.0.1:8000 npm run build   # rewrite 대상은 build 시점에 고정됨
npm start
```
인증은 Phase 1 OIDC 세션을 사용하며 프런트엔드는 권한을 판단하지 않는다(서버 강제). Node 22.22.1에서 검증.
