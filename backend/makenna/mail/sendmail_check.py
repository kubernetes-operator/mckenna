"""Sendmail readiness check — inspects the binary on disk, never executes it, never sends.

Also defines the path allowlist: the sendmail binary is executed with the rendered message on
stdin, so an admin-editable arbitrary path (e.g. /bin/sh) would be command execution. Only the
operator-set env path (SENDMAIL_PATH) and the conventional /usr/sbin/sendmail are allowed.
"""
from __future__ import annotations

import os
import stat
from dataclasses import asdict, dataclass, field

DEFAULT_PATHS = ("/usr/sbin/sendmail",)


def allowed_paths(env_path: str | None) -> tuple[str, ...]:
    paths = list(DEFAULT_PATHS)
    if env_path and os.path.isabs(env_path) and env_path not in paths:
        paths.insert(0, os.path.normpath(env_path))
    return tuple(paths)


def is_allowed(path: str | None, env_path: str | None) -> bool:
    return bool(path) and os.path.isabs(path) and os.path.normpath(path) == path and path in allowed_paths(env_path)


@dataclass
class SendmailReadiness:
    path: str
    allowed: bool
    exists: bool = False
    resolved: str | None = None
    regular_file: bool = False
    executable: bool = False
    owner_ok: bool = False
    not_writable_by_others: bool = False
    problems: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict:
        return {**asdict(self), "ready": self.ready}


def check_sendmail(path: str, env_path: str | None) -> SendmailReadiness:
    r = SendmailReadiness(path=path, allowed=is_allowed(path, env_path))
    if not r.allowed:
        r.problems.append(f"경로가 허용 목록에 없음 (허용: {', '.join(allowed_paths(env_path))}; SENDMAIL_PATH 환경 변수로 지정)")
        return r
    try:
        os.lstat(path)
        r.exists = True
    except OSError:
        r.problems.append("sendmail 프로그램이 설치되어 있지 않음")
        return r
    r.resolved = os.path.realpath(path)
    try:
        st = os.stat(r.resolved)
    except OSError:
        r.problems.append("심볼릭 링크 대상이 없음")
        return r
    r.regular_file = stat.S_ISREG(st.st_mode)
    if not r.regular_file:
        r.problems.append("일반 파일이 아님")
    r.executable = os.access(r.resolved, os.X_OK)
    if not r.executable:
        r.problems.append("현재 사용자에게 실행 권한이 없음")
    r.owner_ok = st.st_uid in (0, os.getuid())
    if not r.owner_ok:
        r.problems.append("소유자가 root 또는 서비스 계정이 아님")
    r.not_writable_by_others = not (st.st_mode & (stat.S_IWGRP | stat.S_IWOTH))
    if not r.not_writable_by_others:
        r.problems.append("그룹/기타 사용자에게 쓰기 권한이 있음")
    return r
