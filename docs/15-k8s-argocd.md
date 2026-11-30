# Kubernetes(Argo CD) 배포

2026-11-30 사용자 요청: 운영 중인 Kubernetes(Argo CD) 또는 Linux 서버 중 적절한 곳에 배포하고 직접 확인할 수 있게 한다.
판단: 다른 사내 앱과 같은 방식(GitHub 저장소 → Argo CD → 공용 Gateway, 사내 레지스트리, NFS 스토리지)으로
**Kubernetes에 배포**한다. Linux 서버 한 대에 올릴 때는 Docker Compose(docs/14) 방식을 쓴다.

## 구성 (`deploy/k8s`, kustomize)
| 리소스 | 내용 |
|---|---|
| Namespace | `mckenna` (Argo CD `CreateNamespace=true`) |
| StatefulSet `postgres` | postgres:17-alpine, PVC 5Gi (`nfs-nas-sc-main`) |
| Deployment `api` | `registry.local.cloud:5000/mckenna/api:<tag>`, 1개(파일 로그인), 시작 전 DB 마이그레이션(initContainer), PVC 1Gi `/data`(계정 파일·원본) |
| Deployment `web` | `registry.local.cloud:5000/mckenna/web:<tag>` |
| ConfigMap `mckenna-config` | 메일 OFF·모의 발송, 자동 공개 OFF, EOS 자동 수집 kubernetes·rocky·ubuntu |
| Secret `mckenna-env` | **git에 없음.** 운영자가 `deploy/k8s/create-secret.sh`로 생성(무작위 값, 출력 안 함) |
| CronJob `collector` | 정기 자동 수집 매일 06:00 KST (동시 실행 금지, 재시도 1회, 10분 제한). 수동 수집은 관리자 > 작업 관리 |
| HTTPRoute `mckenna-route` | 공용 `default/gateway`, 호스트 `newsletter.studiobasa.com` |
| Argo CD Application | `deploy/argocd/mckenna.yaml` (main 브랜치 `deploy/k8s`, 자동 동기화) |

## 배포 순서
1. (운영자) Secret 생성: `deploy/k8s/create-secret.sh`
2. (승인 후) 이미지 빌드·푸시 + 태그 고정: `scripts/release_images.sh` → 변경된 `deploy/k8s/kustomization.yaml`을 main에 반영
3. (승인 후) Argo CD 등록: `kubectl apply -f deploy/argocd/mckenna.yaml`
4. (운영자) 최초 관리자: `kubectl -n mckenna exec -it deploy/api -- python -m makenna.auth_file init-admin /data/secrets/users` (임시 비밀번호 직접 입력)

## 확인
```bash
kubectl -n argocd get application mckenna          # Synced / Healthy
kubectl -n mckenna get pods                         # postgres-0, api-*, web-* Running
kubectl -n mckenna port-forward svc/web 3000:3000   # → 브라우저 http://localhost:3000/login
```
- port-forward는 DNS·인증서 변경 없이 바로 확인하는 방법이다(쿠키 Secure 설정도 localhost에서는 동작).
- 공개 주소: **https://newsletter.studiobasa.com** (2026-11-30 사용자가 DNS 등록, 승인 후 공용 인증서 `default/letsencrypt-issuer-public-cert` dnsNames에 추가·재발급). 로그인 쿠키가 Secure라 http가 아닌 https로 접속한다.

## 업데이트
코드 변경을 main에 머지 → `scripts/release_images.sh`(승인 후) → 태그 변경 커밋을 main에 머지 → Argo CD가 자동 반영.

## 되돌리기 / 삭제
- 되돌리기: `deploy/k8s/kustomization.yaml`의 `newTag`를 이전 값으로 되돌려 main에 머지.
- 삭제는 데이터(PVC) 삭제를 동반할 수 있으므로 승인 후 진행.

## 배포 기록
| 날짜 | 내용 |
|---|---|
| 2026-11-30 | 이미지 `registry.local.cloud:5000/mckenna/{api,web}:d20695944d45` 푸시, Argo CD Application `mckenna` 등록(승인). Secret·최초 관리자는 사용자가 생성. DB 마이그레이션 `0005_lifecycle_unpublish`까지 적용 확인. 도메인 newsletter.studiobasa.com, 공용 인증서에 호스트 추가(승인) 후 https 200 확인, 기존 도메인(test2·note·lyon·health) https 200 유지 확인 |
