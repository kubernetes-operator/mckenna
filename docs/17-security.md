# 보안 권고 (로드맵 4단계)

## 출처 (공식, 읽기 전용, 1회 조회/출처, 재시도 없음)
| 출처 | 내용 | 이용 조건 |
|---|---|---|
| Kubernetes 공식 CVE 피드 `kubernetes.io/docs/reference/issues-security/official-cve-feed/index.json` | Kubernetes CVE, 상태(fixed/open), 제조사 기재 CVSS | CC BY 4.0 |
| 프로젝트별 GitHub 보안 권고 `api.github.com/repos/<repo>/security-advisories` | Kubespray, Cilium, Calico, containerd, runc, CoreDNS, etcd, Gateway API, Envoy, Helm의 GHSA, 영향 범위·패치 버전 | GitHub API 약관 |
| CISA KEV `www.cisa.gov/.../known_exploited_vulnerabilities.json` | 실제 악용 확인 CVE 목록 | 미국 정부 저작물(퍼블릭 도메인) |

- Kubernetes 피드의 CVSS 문구는 형식이 제각각이라, "CVSS Rating" 부분에 **적힌 값만** 읽는다(점수로 심각도를 계산하지 않음). 없으면 미확인.
- 초안(draft) 권고, 다른 저장소를 가리키는 링크, CVE 형식이 아닌 ID는 건너뛴다.

## OS 보안 공지 (2026-12-02, 연장 지원 포함)
| OS | 출처 (공식 API) | 이용 조건 | 연장 지원 |
|---|---|---|---|
| Ubuntu | `ubuntu.com/security/notices.json` (USN, 최신 20건/회 — API 최대값) | Canonical 약관(사용자 승인) | ESM/Ubuntu Pro 패키지(`~esm`)를 릴리스별로 "(Ubuntu Pro/ESM)" 표시 |
| Rocky Linux | `apollo.build.resf.org/api/v3/advisories` (RLSA, 최신 20건/회) | RESF 공개 errata | 영향 메이저 버전 전체 |
| RHEL | `access.redhat.com/hydra/rest/securitydata/csaf.json` (RHSA, 최신 50건/회) | **CC BY 4.0**(access.redhat.com/security/data), 공개 화면에 출처 표시 | 권고가 패키지를 내는 모든 버전(`el9_4` → RHEL 9.4, `el7_9` → RHEL 7.9). EUS/ELS 여부는 패키지 이름에 없으므로 표시하지 않음(추측 금지) |

- Ubuntu USN에는 심각도 필드가 없어 KEV가 아니면 "미확인"으로 둔다(CVE별 우선순위 조회는 추후).
- **Windows Server(MSRC CVRF API)는 수집하지 않음**: Microsoft가 프로그램 접근용 API로 안내하지만 데이터 이용 조건을 확인하지 못함 — 사용자 결정 대기.

## 우선순위 (docs/04)
P0 = CISA KEV 등재(실제 악용) · P1 = Critical · P2 = High · P3 = Medium/Low · 미확인 = 심각도 미기재. CVSS만으로 정하지 않는다.

## 변경 추적 · 공개
- (발행처, 권고 ID)별 1행. 내용 hash가 바뀌면 `advisory_revisions`에 바뀐 항목과 함께 기록(심각도 상향, 패치 버전, 철회 등). 덮어쓰기만 하지 않는다.
- 공개 화면은 **승인 시점의 내용(snapshot)** 을 보여 준다. 이후 제조사가 수정하면 관리자 화면에 "변경됨 · 재승인 필요"로 표시되고, 재승인 전까지 공개 내용은 그대로다.
- 공개 취소 가능. 고객 환경 영향은 별도 확인이 필요하다는 안내를 공개 화면에 표시.

## 수집 · 감시
- 작업 관리 > `지금 수집` > "보안 권고 (공식 권고·CISA KEV)" — 긴급 시 즉시 실행.
- **보안 감시** 켜기/끄기(작업 관리): 켜면 15분마다(CronJob `security-watch`, 배포 승인 후 추가) 수집. 꺼져 있으면 CronJob이 바로 종료(`python -m makenna.collect --watch`).
- 정기 수집(`makenna.collect`)에 보안 권고 포함.
- GitHub 비인증 한도 60회/시간: 감시(10회/15분 = 40회/시간) + 버전 수집을 함께 쓰려면 운영자가 Secret에 읽기 전용 `GITHUB_TOKEN` 추가를 권장.

## 화면 · API
- 공개 `/security` (CSV), 관리자 보안 권고(필터: 우선순위·승인 대기·변경됨, 승인·공개 취소), 대시보드 "새 긴급 보안 권고(7일)".
- `GET /api/v1/admin/security`, `POST /api/v1/admin/security/{approve,unpublish}`, `PUT /api/v1/admin/security/watch`, `GET /api/v1/public/security`, `POST /api/v1/admin/jobs {type: security_collect}`. DB 0007.

## 긴급 알림 (F02, 2026-12-02)
- 수집(정기·보안 감시·지금 수집)에서 **신규 또는 변경된 P0/P1** 권고가 나오면 관리자 대시보드 "알림"에 1건씩 표시(같은 내용은 중복 알림 없음). 링크를 누르면 보안 권고 화면이 그 권고로 검색된 상태로 열린다.
- 보안 리포트 초안은 승인된 권고로만 만들 수 있으므로, 알림 → 권고 확인·승인 → 리포트 편집 `보안 리포트 생성` 순서.
- 메일 알림은 실제 MTA 승인 후.

## 아직 없음
- 메일 알림(실제 MTA 결정 후). OS(Ubuntu/RHEL/Rocky/Windows) 보안 공지, NVD/OSV/EPSS 보완은 미수집 범위로 명시.
