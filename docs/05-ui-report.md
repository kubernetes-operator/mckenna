# UI 및 뉴스레터 명세

승인 기준은 `mockups/playce-tech-intelligence-v0.2.html`. 흰색/회색, 표 중심, 위험도만 제한적 색상. 데스크톱 우선 및 반응형. 실제 구현은 목업의 정보 배치, 메뉴, 출처 링크를 유지한다.

공개: 홈, Weekly, Security, Versions, Lifecycle/EOS, Compatibility, Archive. 표의 각 행에 정확한 공식 원문 링크, 확인 시각, 미확인 상태. 새 탭 rel=noopener noreferrer. 버전별 필터, 검색, CSV에 source_url 포함. 공개 데이터는 승인 스냅샷만.
관리자: Dashboard, Jobs, Sources, Report Studio, Publications, 인증·설정·감사. 작업별 실행/재시도, 진행률, 로그, 마지막 성공/실패, 다음 실행, 보안 감시 on/off. 생성과 발행 버튼 분리.
Studio: 좌측 블록 목록, 중앙 A4 미리보기, 우측 속성/출처. 제목, 본문, 이미지 교체/크기, 표 항목 선택, 순서, 블록 재생성, 저장/복원. 사실 필드 잠금 및 근거 수정 이력. 이미지 권리/출처 저장. 외부 문서 지시문 무시, AI 결과는 JSON schema 검증, 수치/날짜는 DB 직접 바인딩, 근거 없는 문장 차단.

주간 A4: 헤더(호수/기간/발행일), 주간 토픽 및 100자평, K8s/Kubespray, 컴포넌트/OS, 보안, EOS, 공식 링크/상세 링크. 보안 A4: 제목/등급, 권고 ID, 영향 버전, 패치, 공식 우회 및 운영 영향, 근거/수정일. 표지 없음. A4 210×297mm, Chromium PDF 출력 후 페이지 수 1 확인; 초과 시 발행 차단 및 편집 안내. 상세 정보는 웹으로 연결. 한국어 폰트 배포 환경에 설치하고 인쇄 검증. PDF/HTML/MD는 동일 revision으로 생성; 발행 후 수정은 새 revision.

v0.3 목업 기준: 관리자 회사 정보, 메일 발송 메뉴 및 EOS 상태 필터 추가. 회사 정보 없는 경우 기존 헤더 유지. 실제 구현에서 그룹 관리/발송 상세 및 사용자 지정 EOS 기간 필터 추가 (목업에 모든 기능이 구현된 것은 아님).
