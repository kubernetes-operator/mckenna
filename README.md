# Makenna — Playce Tech Intelligence

검토용 v0.3 웹 목업을 기준으로 개발하는 기술 정보 수집·뉴스레터 발행 플랫폼.
설치 목표 경로: `/ai/mckenna`. 제품 표시명은 Playce Tech Intelligence로 유지한다.

## 처음 실행
`docs/12-local-setup.md`: `scripts/init_env.py`로 `.env` 생성 → `init-admin`으로 최초 관리자 생성 → `scripts/run_local.sh`로 실행 → 첫 로그인에서 비밀번호 변경.

## 확인 · 배포
- 확인: `scripts/verify.sh [--e2e] [--docker] [--live]`
- 다른 서버 배포(Docker Compose): `docs/14-deploy.md`
- Kubernetes(Argo CD) 배포: `docs/15-k8s-argocd.md`

## 시작
1. `mockups/playce-tech-intelligence-v0.3.html`을 브라우저에서 열어 승인 UI를 확인한다.
2. `AGENTS.md`, `docs/` 전체, `config/sources.yaml`을 읽는다.
3. `docs/06-roadmap.md`의 Phase 1부터 구현한다. 각 단계 테스트 후 다음 단계로 이동한다.
4. `STATUS.md`에 구현·검증·미해결 사항을 기록한다.

```bash
cd /ai/mckenna
 git init
 codex # 또는 claude
```
초기 프롬프트: `AGENTS.md와 docs 전체 및 v0.3 검토 목업을 읽고 Phase 1의 구현 계획과 변경 파일을 제시한 후 Phase 1을 구현하고 테스트하라. 실제 외부 발행 및 운영 배포는 하지 마라. STATUS.md를 갱신하라.`

이 패키지는 개발 명세와 목업, 초기 디렉터리 및 설정 예시이며 실행 가능한 백엔드나 운영 서비스는 아직 없다. 목업 수치는 실제 데이터가 아니다.

- v0.3 추가 요구사항: `docs/08-branding-mail-history.md` 필독. 기존 v0.2 승인 원본은 보존. 회사 정보 선택, 메일 발송 기본 OFF, EOS 과거 5년 backfill. 실제 MTA/도메인/수신자 미정.
