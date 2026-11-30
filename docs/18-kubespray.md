# Kubespray 호환성 (로드맵 3단계)

## 수집 방법
1. 공식 GitHub 릴리스에서 최근 안정판 태그 4개를 고른다(사전 릴리스 제외).
2. 태그의 커밋 SHA를 GitHub API로 확인한다(`/repos/kubernetes-sigs/kubespray/commits/<tag>`).
3. 그 SHA의 설정 파일을 `raw.githubusercontent.com`에서 읽는다: `roles/kubespray_defaults/{defaults/main/main.yml, defaults/main/download.yml, vars/main/main.yml, vars/main/checksums.yml}` (예전 태그는 `roles/kubespray-defaults/...`).
4. 컴포넌트 기본값을 해석한다. **Jinja를 실행하지 않고** 아래 형식만 해석하며, 나머지는 미확인으로 두고 원래 식을 보관한다(추측 금지).
   - 직접 값 `cilium_version: "1.20.2"`
   - 체크섬 목록의 첫/마지막 키 `{{ (runc_checksums['amd64'] | dict2items)[0].key }}` (`.no_arch` 포함)
   - 다른 변수 참조 `{{ calico_version }}`
   - Kubernetes minor별 표 `{{ etcd_supported_versions[kube_major_version] }}`
   - 버전 상한 선택 `{{ (etcd_binary_checksums['amd64'].keys() | select('version', '3.7', '<'))[0] }}`
5. 각 값의 근거 = 그 SHA의 파일·줄 링크(`github.com/kubernetes-sigs/kubespray/blob/<sha>/<path>#L<n>`).

## 표시
- 컴포넌트: Kubernetes, etcd, containerd, runc, CoreDNS, Cilium, Calico, Flannel, CNI plugins, Helm, Gateway API, metrics-server, cert-manager.
- **기본값**(default)과 **Kubernetes 지원 범위**(kubelet 체크섬이 있는 최소~최대, 예전 태그는 `kube_version_min_required`~기본값)를 구분한다. 기본값이 모든 OS·CNI 조합의 지원을 뜻하지 않는다고 화면에 명시.
- Upstream 최신 = 버전 추적의 승인된 최신 안정판.
- **내부 검증**은 운영자가 직접 표시(메모 포함). 수집 결과와 섞지 않는다.
- 태그·SHA가 같으면 다시 수집해도 중복되지 않는다. 태그가 다른 커밋으로 옮겨지면 새 행으로 기록.

## 화면 · API
공개 `/compatibility`, 관리자 Kubespray 호환성(승인·공개 취소·내부 검증 표시/해제), 작업 관리 `지금 수집` "Kubespray 호환성", 정기 수집 포함.
`GET /api/v1/admin/compatibility`, `POST /api/v1/admin/compatibility/{approve,unpublish,validate,unvalidate}`, `GET /api/v1/public/compatibility`. DB 0008.

실제 확인(2026-11-30, v2.32.0): Kubernetes 1.36.4(지원 1.34.0~1.36.4), etcd 3.6.14, containerd 2.3.5, runc 1.4.3, CoreDNS 1.14.2, Cilium 1.20.2, Calico 3.31.7 등 해석, cert-manager 등 일부는 형식에 따라 미확인.
