"""scripts/init_env.py: generated .env has fresh secrets, mode 600, never prints values."""
import importlib.util
import stat
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("init_env", Path(__file__).resolve().parents[2] / "scripts/init_env.py")
ie = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ie)


def run(monkeypatch, tmp_path, *args):
    monkeypatch.setattr(ie, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["init_env", "--out", str(tmp_path / ".env"), *args])
    return ie.main()


@pytest.mark.parametrize("pg", [False, True])
def test_create_env(tmp_path, monkeypatch, capsys, pg):
    assert run(monkeypatch, tmp_path, *(["--postgres"] if pg else [])) == 0
    p = tmp_path / ".env"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    env = ie.parse_env(p.read_text())
    out = capsys.readouterr().out
    for k in ("MAKENNA_SESSION_SECRET", "MAIL_UNSUBSCRIBE_SECRET"):
        assert len(env[k]) == 64 and env[k] not in out
    assert env["MAIL_ENABLED"] == "false" and env["MAIL_TRANSPORT"] == "mock" and env["MAKENNA_ALLOW_REAL_MAIL"] == "false"
    assert env["AUTO_PUBLISH"] == "false" and env["MAKENNA_LIFECYCLE_SOURCES"] == "kubernetes,rocky,ubuntu"
    assert env["MAKENNA_OBJECT_DIR"] == str(tmp_path / "var/objects")
    assert env["MAKENNA_USERS_FILE"] == str(tmp_path / "secrets/users")
    assert stat.S_IMODE((tmp_path / "secrets").stat().st_mode) == 0o700
    if pg:
        assert env["POSTGRES_PASSWORD"] and env["POSTGRES_PASSWORD"] in env["DATABASE_URL"]
        assert env["POSTGRES_PASSWORD"] not in out
    else:
        assert env["DATABASE_URL"].startswith("sqlite:///")
    # two runs never share secrets; existing file is never overwritten
    assert run(monkeypatch, tmp_path) == 2
    assert ie.parse_env(p.read_text()) == env


def test_template_has_no_secret_values(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["init_env", "--template", "--postgres"])
    assert ie.main() == 0
    env = ie.parse_env(capsys.readouterr().out)
    assert all(env[k] == "" for k in ("MAKENNA_SESSION_SECRET", "MAIL_UNSUBSCRIBE_SECRET", "POSTGRES_PASSWORD",
                                       "DATABASE_URL", "SMTP_PASSWORD"))


def test_check(tmp_path, monkeypatch, capsys):
    assert run(monkeypatch, tmp_path) == 0
    capsys.readouterr()
    assert run(monkeypatch, tmp_path, "--check") == 1  # users file not created yet
    assert "init-admin" in capsys.readouterr().out
    users = tmp_path / "secrets/users"
    users.write_text("")
    users.chmod(0o600)
    assert run(monkeypatch, tmp_path, "--check") == 0
    (tmp_path / ".env").chmod(0o644)
    assert run(monkeypatch, tmp_path, "--check") == 1
    out = capsys.readouterr().out
    assert "chmod 600" in out and ie.parse_env((tmp_path / ".env").read_text())["MAKENNA_SESSION_SECRET"] not in out


def test_docker_env(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ie, "ROOT", tmp_path)
    (tmp_path / "deploy" / "docker-compose").mkdir(parents=True)
    monkeypatch.setattr(sys, "argv", ["init_env", "--docker"])
    monkeypatch.setattr(ie.argparse.ArgumentParser, "parse_args",
                        lambda self, *a, **k: ie.argparse.Namespace(out=str(tmp_path / ".env"), postgres=False,
                                                                     docker=True, check=False, template=False))
    assert ie.main() == 0
    p = tmp_path / "deploy" / "docker-compose" / ".env"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and not (tmp_path / ".env").exists()
    env = ie.parse_env(p.read_text())
    out = capsys.readouterr().out
    assert env["DATABASE_URL"].startswith("postgresql+psycopg://makenna:") and "@postgres:5432/" in env["DATABASE_URL"]
    assert env["POSTGRES_PASSWORD"] in env["DATABASE_URL"] and env["POSTGRES_PASSWORD"] not in out
    assert env["MAKENNA_USERS_FILE"] == "/data/secrets/users" and env["MAKENNA_API_ORIGIN"] == "http://api:8000"
    assert env["MAKENNA_COOKIE_SECURE"] == "true" and env["MAKENNA_WEB_BIND"] == "127.0.0.1"
    assert env["MAIL_ENABLED"] == "false" and env["AUTO_PUBLISH"] == "false"
    assert not (tmp_path / "secrets").exists()  # container paths are not created on the host
    assert ie.check(p) == 0
