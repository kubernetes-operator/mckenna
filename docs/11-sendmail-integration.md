# Sendmail 연동 가이드

현재 서버에는 sendmail이 설치되어 있지 않다(2026-11-29 확인: `/usr/sbin/sendmail` 없음).
코드는 연동 가능한 상태이며, 아래 절차를 운영자가 진행한 뒤 별도 승인으로 첫 실제 발송을 검증한다.

## 1. 동작 방식
- Makenna는 `[경로, "-i", "-f", 발신주소, "--", 수신주소]`를 셸 없이 실행하고 메시지를 표준 입력으로 넘긴다.
  수신자 1명당 1회 실행, 제한 시간 60초.
- 종료 코드 0 = MTA 접수(최종 수신 보장 아님), 75(EX_TEMPFAIL) = 일시 실패 → 재시도, 그 외 = 영구 실패, 제한 시간 초과 = 결과 불명(자동 재전송 안 함).
- 경로 허용 목록: `SENDMAIL_PATH` 환경 변수 값과 `/usr/sbin/sendmail`만 허용.
  관리자 화면/API에서 임의 경로(예: `/bin/sh`)로 바꿀 수 없다(명령 실행 방지).

## 2. 설치 예 (운영자 작업, 승인 후 진행)
sendmail 호환 MTA 중 하나를 설치한다. 조직 SMTP relay로 넘기는 구성이면 Postfix null client가 일반적이다.
```bash
# 예: Postfix null client (배포판 패키지명은 환경에 맞게)
sudo apt-get install postfix        # 설치 유형: "Satellite system", relayhost = 조직 relay
sudo postconf -e 'inet_interfaces = loopback-only' 'mydestination =' 'relayhost = [relay.example.org]:587' \
                 'smtp_tls_security_level = encrypt'
sudo systemctl restart postfix
```
- relay 인증이 필요하면 SASL 비밀값은 MTA 설정(예: `/etc/postfix/sasl_passwd`, 권한 600)에 운영자가 직접 넣는다.
  Makenna 저장소나 DB에는 넣지 않는다.
- 발신 도메인의 SPF/DKIM/DMARC를 relay 기준으로 맞춘다.

## 3. Makenna 설정
| 위치 | 값 |
|---|---|
| 환경 변수 `SENDMAIL_PATH` | MTA의 sendmail 경로 (기본 `/usr/sbin/sendmail`) |
| 관리자 화면 › 메일 발송 › 전송 방식 | `Local Sendmail` |
| 관리자 화면 › 발신 주소 | 승인된 발신 주소 |

설정 후 **"Sendmail 연동 점검"** 버튼(또는 `GET /api/v1/admin/mail/sendmail/check`, admin)을 누른다.
점검은 파일만 살펴보며 프로그램을 실행하거나 메일을 보내지 않는다. 확인 항목:
허용 목록 포함, 설치 여부, 링크 대상, 일반 파일, 실행 권한, 소유자(root 또는 서비스 계정), 그룹/기타 쓰기 금지.

## 4. 실제 발송 활성화 (별도 승인 필요)
실제 발송은 다음이 **모두** 충족될 때만 일어난다. 기본값은 모두 꺼져 있다.
1. 환경 변수 `MAIL_ENABLED=true`
2. 관리자 메일 설정 `enabled=true`
3. 전송 방식이 mock이 아님
4. 요청자와 다른 승인자가 대상 수를 확인해 캠페인 승인

테스트 메일(`/mail/test`)은 위에 더해 `MAKENNA_ALLOW_REAL_MAIL=1`이 필요하다.
첫 실제 발송은 승인된 테스트 수신자 그룹(`test`)으로만 진행하고 결과를 STATUS.md에 기록한다.
