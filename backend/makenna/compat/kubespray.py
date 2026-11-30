"""Kubespray compatibility (roadmap phase 3, docs/18-kubespray.md).

For each recent Kubespray release tag the commit SHA is resolved (GitHub API) and the defaults files
are read at that SHA (raw.githubusercontent.com). Component versions are resolved WITHOUT running
Jinja: only these value forms are understood, anything else stays Unknown with the raw expression:

  literal                      cilium_version: "1.20.2"
  first/last checksum key      "{{ (runc_checksums['amd64'] | dict2items)[0].key }}"   (also .no_arch, [-1])
  alias                        "{{ calico_version }}"
  per-Kubernetes-minor table   "{{ etcd_supported_versions[kube_major_version] }}"

Every value keeps the file path and line at that SHA (github.com/.../blob/<sha>/<path>#L<n>), so a
reader sees exactly where Kubespray sets it. A single default never claims support for every OS/CNI
combination (docs/04): "default" is the shipped default; "supported" is the Kubernetes range that
Kubespray ships checksums for. Internal validation is a separate manual mark.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import CompatEntry, JobRun, KubesprayRelease, ProductVersion, Product, utcnow
from ..lifecycle import official as lo
from ..versions import releases as vr

REPO = "kubernetes-sigs/kubespray"
RAW_HOST = "raw.githubusercontent.com"
RAW_ALLOWED = frozenset({RAW_HOST})
TAGS_SHOWN = 4
ROLE_DIRS = ("roles/kubespray_defaults", "roles/kubespray-defaults")  # new / older layout
FILES = ("defaults/main/main.yml", "defaults/main/download.yml", "vars/main/main.yml", "vars/main/checksums.yml")

# component -> (variable, upstream product slug in versions tracking or None)
COMPONENTS: dict[str, tuple[str, str | None]] = {
    "kubernetes": ("kube_version", "kubernetes"),
    "etcd": ("etcd_version", "etcd"),
    "containerd": ("containerd_version", "containerd"),
    "runc": ("runc_version", "runc"),
    "coredns": ("coredns_version", "coredns"),
    "cilium": ("cilium_version", "cilium"),
    "calico": ("calico_version", "calico"),
    "flannel": ("flannel_version", None),
    "cni-plugins": ("cni_version", None),
    "helm": ("helm_version", "helm"),
    "gateway-api": ("gateway_api_version", "gateway-api"),
    "metrics-server": ("metrics_server_version", None),
    "cert-manager": ("cert_manager_version", None),
}
LABELS = {"kubernetes": "Kubernetes", "etcd": "etcd", "containerd": "containerd", "runc": "runc", "coredns": "CoreDNS",
          "cilium": "Cilium", "calico": "Calico", "flannel": "Flannel", "cni-plugins": "CNI plugins", "helm": "Helm",
          "gateway-api": "Gateway API", "metrics-server": "metrics-server", "cert-manager": "cert-manager"}


# ---------------------------------------------------------------- resolver (pure)
@dataclass
class Files:
    """path -> lines, for one tag at one SHA."""
    lines: dict[str, list[str]] = field(default_factory=dict)

    def find_def(self, var: str) -> tuple[str, int, str] | None:
        rx = re.compile(rf"^{re.escape(var)}:\s*(.*?)\s*$")
        for path, ls in self.lines.items():
            for i, ln in enumerate(ls, 1):
                m = rx.match(ln)
                if m:
                    return path, i, m.group(1)
        return None

    def block_keys(self, name: str, sub: str | None) -> list[tuple[str, str, int, str]]:
        """Keys (with value) of a YAML mapping `name:` (optionally its `sub:` child), in file order."""
        for path, ls in self.lines.items():
            for i, ln in enumerate(ls):
                if ln.rstrip() != f"{name}:":
                    continue
                j, indent = i + 1, None
                if sub is not None:
                    while j < len(ls) and not re.match(rf"^\s+{re.escape(sub)}:\s*$", ls[j]):
                        if ls[j] and not ls[j].startswith((" ", "#")):
                            return []
                        j += 1
                    j += 1
                out = []
                while j < len(ls):
                    m = re.match(r"^(\s+)['\"]?([^'\"\s:]+)['\"]?:\s*(.*?)\s*$", ls[j])
                    if not m or (indent is not None and len(m.group(1)) != indent):
                        if ls[j].strip() == "" or ls[j].lstrip().startswith("#"):
                            j += 1
                            continue
                        break
                    indent = len(m.group(1))
                    out.append((m.group(2), path, j + 1, m.group(3)))
                    j += 1
                return out
        return []


def _unquote(s: str) -> str:
    s = s.split(" #", 1)[0].strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", norm(v).split("-")[0])[:4])


def norm(v: str) -> str:
    return v[1:] if re.match(r"^v\d", v) else v


VERSION_RE = re.compile(r"^v?\d+(\.\d+){1,3}([-+][0-9A-Za-z.-]+)?$")
CHECKSUM_RE = re.compile(r"^\{\{\s*\(\s*(\w+)(?:\['(\w+)'\]|\.(\w+))\s*\|\s*dict2items\s*\)\[(0|-1)\]\.key\s*\}\}$")
ALIAS_RE = re.compile(r"^\{\{\s*(\w+)\s*\}\}$")
SELECT_LT_RE = re.compile(r"^\{\{\s*\(\s*(\w+)\['(\w+)'\]\.keys\(\)\s*\|\s*select\('version',\s*'([\d.]+)',\s*'<'\)\s*\)\[0\]\s*\}\}$")
TABLE_RE = re.compile(r"^\{\{\s*(\w+_supported_versions)\[kube_major_version\]\s*\}\}$")


@dataclass(frozen=True)
class Resolved:
    version: str | None
    path: str | None
    line: int | None
    expression: str | None  # kept when unresolved


def resolve(files: Files, var: str, depth: int = 0) -> Resolved:
    d = files.find_def(var)
    if d is None:
        return Resolved(None, None, None, "(not defined)")
    path, line, raw = d
    return _eval(files, _unquote(raw), path, line, depth)


def _eval(files: Files, val: str, path: str, line: int, depth: int) -> Resolved:
    """Evaluate one value in the supported forms only; otherwise Unknown with the expression kept."""
    if "{{" not in val:
        return Resolved(norm(val), path, line, None) if VERSION_RE.match(val) else Resolved(None, path, line, val)
    m = CHECKSUM_RE.match(val)
    if m:
        keys = files.block_keys(m.group(1), m.group(2) or m.group(3))
        if keys:
            k, p, ln, _ = keys[0] if m.group(4) == "0" else keys[-1]
            if VERSION_RE.match(k):
                return Resolved(norm(k), p, ln, None)
        return Resolved(None, path, line, val)
    m = SELECT_LT_RE.match(val)  # first checksum key (file order) whose version is below a literal bound
    if m:
        bound = _vtuple(m.group(3))
        for k, p, ln, _ in files.block_keys(m.group(1), m.group(2)):
            if VERSION_RE.match(k) and _vtuple(k) < bound:
                return Resolved(norm(k), p, ln, None)
        return Resolved(None, path, line, val)
    m = ALIAS_RE.match(val)
    if m and depth < 4:
        return resolve(files, m.group(1), depth + 1)
    m = TABLE_RE.match(val)
    if m and depth < 4:
        kube = resolve(files, "kube_version", depth + 1)
        if kube.version:
            minor = ".".join(kube.version.split(".")[:2])
            for k, p, ln, v in files.block_keys(m.group(1), None):
                if k == minor:
                    return _eval(files, _unquote(v), p, ln, depth + 1)
    return Resolved(None, path, line, val)


def supported_kubernetes(files: Files) -> tuple[Resolved, Resolved] | None:
    """(min, max) Kubernetes versions Kubespray ships kubelet checksums for."""
    keys = [k for k in files.block_keys("kubelet_checksums", "amd64") if VERSION_RE.match(k[0])]
    if keys:
        hi, lo_ = keys[0], keys[-1]
        return Resolved(norm(lo_[0]), lo_[1], lo_[2], None), Resolved(norm(hi[0]), hi[1], hi[2], None)
    mn = resolve(files, "kube_version_min_required")
    return (mn, resolve(files, "kube_version")) if mn.version else None


# ---------------------------------------------------------------- fetch + store
def raw_url(sha: str, path: str) -> str:
    return f"https://{RAW_HOST}/{REPO}/{sha}/{path}"


def blob_url(sha: str, path: str, line: int | None) -> str:
    return f"https://github.com/{REPO}/blob/{sha}/{path}" + (f"#L{line}" if line else "")


def fetch_raw(url: str) -> lo.Fetched:
    return lo.fetch_official(url, allowed=RAW_ALLOWED)


def fetch_sha(tag: str, fetch_api: Callable[[str], lo.Fetched]) -> str:
    f = fetch_api(f"https://{vr.API_HOST}/repos/{REPO}/commits/{tag}")
    try:
        sha = json.loads(f.body)["sha"]
    except (ValueError, KeyError, TypeError) as e:
        raise lo.SourceFormatError("kubespray: commit lookup failed") from e
    if not re.fullmatch(r"[0-9a-f]{40}", str(sha)):
        raise lo.SourceFormatError("kubespray: bad commit sha")
    return sha


def load_files(sha: str, fetch: Callable[[str], lo.Fetched]) -> tuple[Files, list[str]]:
    files, gaps = Files(), []
    for role in ROLE_DIRS:
        for rel in FILES:
            path = f"{role}/{rel}"
            try:
                files.lines[path] = fetch(raw_url(sha, path)).body.decode("utf-8", "replace").splitlines()
            except lo.SourceError:
                continue  # file absent in this layout
        if files.lines:
            break
    if not files.lines:
        raise lo.SourceFormatError("kubespray: defaults files not found at this commit")
    return files, gaps


def collect(session: Session, *, fetch_api: Callable = vr.fetch_github, fetch: Callable = fetch_raw,
            trigger: str = "manual", triggered_by: str, idempotency_key: str, tags: int = TAGS_SHOWN) -> JobRun:
    existing = session.scalar(select(JobRun).where(JobRun.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    run = JobRun(job_type="kubespray", trigger=trigger, triggered_by=triggered_by[:64],
                 idempotency_key=idempotency_key, status="running", summary={})
    session.add(run)
    session.flush()
    per: dict[str, dict] = {}
    try:
        rels = vr.parse_releases(fetch_api(vr.releases_url(vr.CATALOG["kubespray"])), vr.CATALOG["kubespray"])
        stable = sorted((r for r in rels if r.channel == "stable"), key=lambda r: r.sort_key(), reverse=True)[:tags]
    except (lo.SourceError, ValueError) as exc:
        stable = []
        per["releases"] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "added": 0}
    for r in stable:
        tag = f"v{r.version}"
        try:
            sha = fetch_sha(tag, fetch_api)
            if session.scalar(select(KubesprayRelease).where(KubesprayRelease.tag == tag, KubesprayRelease.sha == sha)):
                per[tag] = {"ok": True, "added": 0, "unchanged": 1}
                continue
            files, gaps = load_files(sha, fetch)
            rel = KubesprayRelease(tag=tag, sha=sha, released_at=r.published_at, source_url=r.url, gaps=gaps)
            session.add(rel)
            session.flush()
            unknown = []
            for comp, (var, _slug) in COMPONENTS.items():
                res = resolve(files, var)
                if res.version is None:
                    unknown.append(comp)
                session.add(CompatEntry(release_id=rel.id, component=comp, relation="default", version=res.version,
                                        variable=var, expression=res.expression, file_path=res.path, line=res.line,
                                        source_url=blob_url(sha, res.path, res.line) if res.path else None))
            rng = supported_kubernetes(files)
            if rng:
                lo_, hi = rng
                session.add(CompatEntry(release_id=rel.id, component="kubernetes", relation="supported",
                                        version=lo_.version, version_max=hi.version, variable="kubelet_checksums",
                                        file_path=hi.path, line=hi.line,
                                        source_url=blob_url(sha, hi.path, hi.line) if hi.path else None))
            rel.gaps = [f"{c}: 값을 해석할 수 없어 미확인" for c in unknown]
            session.flush()
            per[tag] = {"ok": True, "added": 1, "unknown": unknown}
        except (lo.SourceError, ValueError) as exc:
            per[tag] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "added": 0}
    fails = sum(1 for v in per.values() if not v["ok"])
    run.summary = {"products": per, "added": sum(v.get("added", 0) for v in per.values()),
                   "unchanged": sum(v.get("unchanged", 0) for v in per.values())}
    run.status = "failed" if (fails and fails == len(per)) or not per else "partial" if fails else "succeeded"
    run.finished_at = utcnow()
    session.flush()
    return run


# ---------------------------------------------------------------- views
def _upstream(session: Session, published_only: bool) -> dict[str, dict]:
    out = {}
    for comp, (_var, slug) in COMPONENTS.items():
        if not slug:
            continue
        prod = session.scalar(select(Product).where(Product.slug == slug))
        if prod is None:
            continue
        q = select(ProductVersion).where(ProductVersion.product_id == prod.id, ProductVersion.channel == "stable")
        if published_only:
            q = q.where(ProductVersion.approved_at.is_not(None), ProductVersion.unpublished_at.is_(None))
        vs = list(session.scalars(q))
        if vs:
            best = max(vs, key=vr._key)
            out[comp] = {"version": best.normalized_version, "source_url": best.source_url}
    return out


def matrix(session: Session, *, published_only: bool, limit: int = TAGS_SHOWN) -> dict:
    q = select(KubesprayRelease)
    if published_only:
        q = q.where(KubesprayRelease.approved_at.is_not(None), KubesprayRelease.unpublished_at.is_(None))
    rels = sorted(session.scalars(q), key=lambda r: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", r.tag.lstrip("v"))],
                  reverse=True)
    latest_per_tag = {}
    for r in sorted(rels, key=lambda r: r.collected_at):
        latest_per_tag[r.tag] = r  # a moved tag: newest sha wins
    rels = [r for r in rels if latest_per_tag[r.tag] is r][:limit]
    entries = {(e.release_id, e.component, e.relation): e for e in
               session.scalars(select(CompatEntry).where(CompatEntry.release_id.in_([r.id for r in rels])))} if rels else {}
    releases = []
    for r in rels:
        row = {"tag": r.tag, "sha": r.sha, "released_at": r.released_at.isoformat() if r.released_at else None,
               "source_url": r.source_url, "collected_at": r.collected_at.isoformat() if r.collected_at else None,
               "validated": r.validated_at is not None, "validation_note": r.validation_note if r.validated_at else None,
               "gaps": r.gaps, "tree_url": f"https://github.com/{REPO}/tree/{r.sha}"}
        if not published_only:
            row.update({"id": str(r.id), "approval": "unpublished" if r.unpublished_at else "approved" if r.approved_at else "pending",
                        "validated_by": r.validated_by})
        sup = entries.get((r.id, "kubernetes", "supported"))
        row["kubernetes_supported"] = {"min": sup.version, "max": sup.version_max, "source_url": sup.source_url} if sup else None
        row["components"] = {}
        for comp in COMPONENTS:
            e = entries.get((r.id, comp, "default"))
            row["components"][comp] = None if e is None else {
                "version": e.version, "source_url": e.source_url, "file_path": e.file_path, "line": e.line,
                "variable": e.variable, "expression": e.expression}
        releases.append(row)
    return {"components": [{"key": c, "label": LABELS[c]} for c in COMPONENTS], "releases": releases,
            "upstream": _upstream(session, published_only)}


def set_state(session: Session, ids: Iterable[uuid.UUID], *, actor: str, action: str, note: str | None = None) -> dict:
    out = {"changed": 0, "refused": 0}
    now = utcnow()
    for rid in dict.fromkeys(ids):
        r = session.get(KubesprayRelease, rid)
        if r is None:
            out["refused"] += 1
            continue
        if action == "approve":
            r.approved_at, r.approved_by, r.unpublished_at = now, actor, None
        elif action == "unpublish":
            r.unpublished_at = now
        elif action == "validate":
            r.validated_at, r.validated_by, r.validation_note = now, actor, (note or "").strip()[:200] or None
        elif action == "unvalidate":
            r.validated_at = r.validated_by = r.validation_note = None
        out["changed"] += 1
    session.flush()
    return out
