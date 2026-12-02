"""OS security notices incl. extended support (user decision 2026-12-02: "OS 보안은 확장까지 포함").

| OS | Official source (API) | Terms | Extended support |
|---|---|---|---|
| Ubuntu | ubuntu.com/security/notices.json (USN) | Canonical (Ubuntu collection approved by user) | ESM/Ubuntu Pro packages (`~esm`) per release |
| Rocky Linux | apollo.build.resf.org/api/v3/advisories (RLSA) | RESF, openly published errata | all major versions in affected_products |
| RHEL | access.redhat.com/hydra/rest/securitydata/csaf.json (RHSA) | CC BY 4.0 (access.redhat.com/security/data) | every stream the advisory ships packages for (incl. EUS/ELS builds such as el9_4, el7_9) |

Windows Server (MSRC CVRF API) is NOT collected: Microsoft documents the API for programmatic use, but no
data license/terms were found - waiting for the user's decision. Only the most recent notices are read each
run (one request per OS, size-capped); nothing is guessed: no severity -> priority "미확인".
"""
from __future__ import annotations

import json
import re

from ..lifecycle import official as lo

USN_URL = "https://ubuntu.com/security/notices.json?limit=20&offset=0"  # API maximum is 20
ROCKY_URL = "https://apollo.build.resf.org/api/v3/advisories/?size=20&page=1"
RHEL_URL = "https://access.redhat.com/hydra/rest/securitydata/csaf.json?per_page=50"
HOSTS = {"ubuntu": frozenset({"ubuntu.com"}), "rocky": frozenset({"apollo.build.resf.org"}),
         "rhel": frozenset({"access.redhat.com"})}
URLS = {"ubuntu": USN_URL, "rocky": ROCKY_URL, "rhel": RHEL_URL}
OS_SOURCES = tuple(URLS)
ATTRIBUTION = {"rhel": "Red Hat security data © Red Hat, Inc., CC BY 4.0 (access.redhat.com/security/data)"}
SEV = {"critical": "critical", "important": "high", "high": "high", "moderate": "medium", "medium": "medium", "low": "low"}


def fetch(slug: str):
    return lambda url: lo.fetch_official(url, allowed=HOSTS[slug], headers={"Accept": "application/json"})


def _load(f: lo.Fetched, what: str):
    try:
        return json.loads(f.body)
    except ValueError as e:
        raise lo.SourceFormatError(f"{what}: not JSON") from e


def _cves(v) -> list[str]:
    out = []
    for x in v or []:
        c = x.get("cve") if isinstance(x, dict) else x
        if isinstance(c, str) and re.fullmatch(r"CVE-\d{4}-\d{4,}", c):
            out.append(c)
    return sorted(set(out))


def parse_usn(f: lo.Fetched) -> list[dict]:
    data = _load(f, "usn")
    if not isinstance(data, dict) or not isinstance(data.get("notices"), list):
        raise lo.SourceFormatError("usn: unexpected JSON")
    out = []
    for n in data["notices"]:
        nid = str(n.get("id", ""))
        if not re.fullmatch(r"USN-\d+-\d+", nid) or n.get("is_hidden"):
            continue
        affected = []
        for rel, pkgs in (n.get("release_packages") or {}).items():
            vers = sorted({str(p.get("version")) for p in pkgs if isinstance(p, dict) and p.get("version")})
            esm = any("esm" in v for v in vers)
            affected.append({"package": f"Ubuntu {rel}" + (" (Ubuntu Pro/ESM)" if esm else ""), "range": None,
                             "patched": ", ".join(vers[:3]) or None})
        out.append({"issuer": "ubuntu", "advisory_id": nid, "product": "ubuntu", "cves": _cves(n.get("cves_ids")),
                    "title": str(n.get("title", ""))[:500] or nid, "severity": None, "cvss_score": None, "cvss_vector": None,
                    "status": None, "affected": affected, "published_at": _dt(n.get("published")), "vendor_updated_at": None,
                    "withdrawn_at": None, "source_url": f"https://ubuntu.com/security/notices/{nid}"})
    if data["notices"] and not out:
        raise lo.SourceFormatError("usn: no notices parsed")
    return out


def parse_rocky(f: lo.Fetched) -> list[dict]:
    data = _load(f, "rocky errata")
    if not isinstance(data, dict) or not isinstance(data.get("advisories"), list):
        raise lo.SourceFormatError("rocky errata: unexpected JSON")
    out = []
    for a in data["advisories"]:
        name = str(a.get("name", ""))
        if not re.fullmatch(r"RL[SBE]A-\d{4}:\d+", name) or a.get("kind") not in ("Security", None):
            continue
        majors = sorted({p.get("major_version") for p in a.get("affected_products") or [] if p.get("major_version")})
        scores = [float(c["cvss3_base_score"]) for c in a.get("cves") or [] if isinstance(c, dict)
                  and re.fullmatch(r"\d+(\.\d+)?", str(c.get("cvss3_base_score") or ""))]
        out.append({"issuer": "rocky", "advisory_id": name, "product": "rocky", "cves": _cves(a.get("cves")),
                    "title": str(a.get("synopsis") or name)[:500], "severity": SEV.get(str(a.get("severity", "")).lower()),
                    "cvss_score": max(scores) if scores else None, "cvss_vector": None, "status": None,
                    "affected": [{"package": f"Rocky Linux {m}", "range": None, "patched": "공식 권고 참조"} for m in majors],
                    "published_at": _dt(a.get("published_at")), "vendor_updated_at": _dt(a.get("updated_at")),
                    "withdrawn_at": None, "source_url": f"https://errata.rockylinux.org/{name}"})
    return out


DIST_RE = re.compile(r"[.+]el(\d+)(?:[._](\d+))?")


def rhel_streams(packages) -> list[str]:
    """RHEL versions the advisory ships packages for, exactly as the package dist tags state
    (`el9` -> RHEL 9, `el9_4` / `module+el9.4.0` -> RHEL 9.4). Whether a minor is an EUS/ELS stream is
    not encoded in the tag, so it is not claimed here (no guessing)."""
    found = set()
    for p in packages or []:
        for m in DIST_RE.finditer(str(p)):
            major, minor = m.group(1), m.group(2)
            found.add(f"RHEL {major}" if minor is None else f"RHEL {major}.{minor}")
    return sorted(found, key=lambda s: [int(x) for x in re.findall(r"\d+", s)])


def parse_rhel(f: lo.Fetched) -> list[dict]:
    data = _load(f, "rhel security data")
    if not isinstance(data, list):
        raise lo.SourceFormatError("rhel security data: expected a list")
    out = []
    for a in data:
        rid = str(a.get("RHSA", ""))
        if not re.fullmatch(r"RH[SBE]A-\d{4}:\d+", rid):
            continue
        streams = rhel_streams(a.get("released_packages"))
        if not streams:
            continue  # not an RHEL OS stream (e.g. middleware-only advisory)
        out.append({"issuer": "redhat", "advisory_id": rid, "product": "rhel", "cves": _cves(a.get("CVEs")),
                    "title": f"{rid} ({str(a.get('severity') or '').capitalize() or '심각도 미기재'})",
                    "severity": SEV.get(str(a.get("severity", "")).lower()), "cvss_score": None, "cvss_vector": None,
                    "status": None, "affected": [{"package": s, "range": None, "patched": "공식 권고 참조"} for s in streams],
                    "published_at": _dt(a.get("released_on")), "vendor_updated_at": None, "withdrawn_at": None,
                    "source_url": f"https://access.redhat.com/errata/{rid}"})
    return out


def _dt(v):
    from .advisories import _dt as dt
    return dt(v)


PARSERS = {"ubuntu": parse_usn, "rocky": parse_rocky, "rhel": parse_rhel}
