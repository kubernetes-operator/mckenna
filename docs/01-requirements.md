# 기능 요구사항

| ID | 기능 | 수용 기준 |
|---|---|---|
| F01 | 주간 수집 | 일요일 13시 KST부터 뉴스, K8s, 컴포넌트, Kubespray, OS, EOS, 보안 수집; 선행 작업 완료 후 초안 생성; 18시 발행 후보 |
| F02 | 보안 감시 | 활성화 시 15분 기본 주기(변경 가능), 공식 긴급 패치/권고 신규 및 수정 감지, 긴급 초안 자동 생성 및 알림; 중지 가능 |
| F03 | 수동 실행 | 전체/뉴스/버전/Kubespray/OS/EOS/보안 수집, 기존 데이터로 생성, 실패 재시도; 각각 작업 ID 반환 |
| F04 | 버전 관리 | 안정판, 지원 minor별 최신 patch, prerelease, Kubespray 기본, 공식 지원, 내부 검증 구분 |
| F05 | EOS | 일반 유지보수, 보안지원, 연장지원, EOL/EOS 구분, 근거와 확인 시각, Unknown 지원, CSV |
| F06 | 호환성 | Kubespray tag별 기본값 및 공식 지원 범위 분리; commit SHA와 파일 링크; 내부 검증 별도 |
| F07 | 뉴스레터 | 주간 주요 이슈 1개와 100자평(공백 포함 90~110자 제안), Kubernetes/Kubespray/컴포넌트/OS/보안/EOS 변경 요약, A4 1장, 표지 없음 |
| F08 | 보안 리포트 | CVE/권고 ID, 영향 범위, 패치/우회, 긴급도, 원본 링크, 검증 시각, A4 1장 |
| F09 | 편집 | 블록별 문구, 이미지, 표, 순서, 선택 블록 AI 재생성, 수정본 저장/복원, A4 미리보기 |
| F10 | 발행 | 승인된 revision만 공개, HTML/PDF/Markdown, 발행 이력 및 정정 이력 |
| F11 | 공개 포털 | 로그인 없이 공개 홈/주간/보안/버전/EOS/호환성/아카이브; 각 기술 사실의 직접 근거 링크 |
| F12 | 관리자 | OIDC 인증 및 역할, 대시보드/작업 로그/수집 출처/편집/발행 이력, 수동 버튼 |
| F13 | 출처 | 활성화, 주기, 연결 테스트, 마지막 성공/실패, 원본 스냅샷, 공식 링크 |
| F14 | 운영 | Docker Compose 개발 환경 및 Helm 배포, 백업/복구, 메트릭, 장애 알림 |

초기 대상: Kubernetes, Kubespray, Cilium, Calico, containerd, runc, CoreDNS, etcd, Gateway API, Envoy, Helm, Ubuntu, Rocky Linux, RHEL, Windows Server 2022/2025. 다음 단계: NFS CSI, Prometheus, Grafana, metrics-server, Velero, Harbor, NVIDIA Driver/GPU Operator/CUDA, OpenStack, Ceph/Rook/Trident, KVM/QEMU/libvirt, Argo CD/Jenkins/GitLab, Cluster API 등. 보안은 등록된 모든 활성 제품과 의존성에 적용하며 미수집 범위를 명시한다.

## v0.3 추가 기능
회사명/로고 선택 설정, Sendmail 연동 및 수신 그룹/발송 이력, 최근 5년 EOS 이력 검색 및 backfill은 `08-branding-mail-history.md`의 요구사항을 적용한다.
