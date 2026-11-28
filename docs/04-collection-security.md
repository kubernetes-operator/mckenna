# 정보 수집·보안·EOS 정책

`config/sources.yaml`은 출처 후보 seed이며 운영 활성화 전 실제 URL, 인증, 이용조건, API schema, rate limit 및 fixture를 검증한다. 공식 프로젝트/제조사 보안 권고 우선, NVD/CISA KEV/OSV/EPSS 보완. 뉴스 전문 매체는 토픽 발굴용으로만 사용. API/RSS/Atom/Git 우선, HTML parser 차선, 동적 브라우저 최후. ETag/Last-Modified, pagination, cursor, backoff, timeout, 변경 hash, 수집 원문 보관 정책. 신규 권고뿐 아니라 기존 권고의 영향 범위/패치/점수/철회도 추적한다.

Kubespray는 tag/commit 고정 checkout으로 기본 변수와 지원 문서 추출; Ansible 변수 우선순위와 조건별 값 고려. 단일 기본값으로 모든 OS/CNI 조합의 지원을 주장하지 않는다. 근거 링크는 해당 SHA의 파일/행 또는 공식 release 문서. kubeadm은 Kubernetes와 연계.

EOS는 공식 발표 날짜 우선. 정책으로 계산한 날짜는 calculated 표시 및 계산 근거 기록, 불명확하면 Unknown. 보안지원과 연장지원 분리. D-180/90/30 알림, 만료일 도달 Expired. 지원 상태와 운영 권고 별도.

보안 우선순위: P0 실제 악용/중대한 운영 영향, P1 공식 긴급 패치/Critical, P2 High, P3 기타, Pending 미확인. CVSS만으로 결정하지 않고 영향 버전/KEV/제조사 권고/패치 확인. 새 이벤트 또는 중요한 revision에 대해 중복 없는 초안 생성 및 관리자 알림. 기본 자동 발행 금지. polling은 즉시성 보장 없음; 공식 push 가능 시 추가. 감시 지연 및 실패 경보. 실제 설치 환경 연계 전에는 고객 영향 확정 금지.
