# 버전 추적 (로드맵 2단계)

2026-11-30 `/loop 모든 페이즈를 구축해서 보여줘` 요청에 따라 구현.

## 출처
각 프로젝트의 **공식 GitHub 저장소 릴리스** (`https://api.github.com/repos/<repo>/releases`, 1회 조회/프로젝트, 재시도 없음).

| 제품 | 저장소 | 제품 | 저장소 |
|---|---|---|---|
| Kubernetes | kubernetes/kubernetes | CoreDNS | coredns/coredns |
| Kubespray | kubernetes-sigs/kubespray | etcd | etcd-io/etcd |
| Cilium | cilium/cilium | Gateway API | kubernetes-sigs/gateway-api |
| Calico | projectcalico/calico | Envoy | envoyproxy/envoy |
| containerd | containerd/containerd | Helm | helm/helm (응답이 커서 40개씩) |
| runc | opencontainers/runc | | |

- `v1.2.3` / `v1.2.3-rc.1` 형식 태그만 기록한다. 다른 형식(`api/v1.0.0` 등), 초안(draft), 다른 저장소를 가리키는 링크는 건너뛴다. 추측하지 않는다.
- GitHub prerelease 표시 또는 `-rc` 등 접미사 = 사전 릴리스.
- 근거: 각 버전의 GitHub 릴리스 페이지 URL, 조회 응답의 sha256(원문은 보관하지 않음), 확인 시각.
- 비인증 조회는 시간당 60회 제한. 더 자주 수집하려면 운영자가 Secret에 `GITHUB_TOKEN`(읽기 전용)을 추가한다. 토큰 값은 기록·출력하지 않는다.

## 화면
- 공개 `/versions`: 제품별 최신 안정판, 최근 minor 4개의 최신 패치, 더 새로운 사전 릴리스. 지원 상태는 **승인된 EOS 기록**이 있는 minor만 표시(Kubernetes). CSV.
- 관리자 > 버전 추적: 같은 행 + 공개 상태, 선택 승인 / 선택 공개 취소 / 대기 항목 모두 승인. **승인한 버전만 공개**(자동 공개 OFF). 새 패치는 승인 전까지 공개 화면에 나오지 않고 이전 승인 버전이 보인다.
- 작업 관리: `지금 수집`에서 "버전 (공식 GitHub 릴리스)" 선택 가능, 수집 이력에 종류 "버전".

## 정기 수집
`python -m makenna.collect --triggered-by scheduler`가 EOS와 버전을 차례로 수집한다(CronJob 명령 변경은 배포 승인 후 반영).

## API
`GET /api/v1/admin/versions`, `POST /api/v1/admin/versions/{approve,unpublish}`, `GET /api/v1/public/versions[?format=csv]`, `POST /api/v1/admin/jobs {type: versions_collect}`. DB 0006(`product_versions` 근거·승인 열, `job_runs`).
