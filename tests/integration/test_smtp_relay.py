"""SMTP relay transport against a LOCAL aiosmtpd fixture on 127.0.0.1 (no external mail)."""
import shutil
import socket
import ssl
import subprocess
import threading

import pytest
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import SMTP

from makenna.mail.message import RenderedMail, build_message
from makenna.mail.transports import ACCEPTED, PERMANENT, TEMPORARY, UNKNOWN, SmtpRelayTransport

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI needed for fixture certs")


class Handler:
    def __init__(self):
        self.messages = []

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if address.startswith("temp"):
            return "451 4.3.0 try later"
        if address.startswith("perm"):
            return "550 5.1.1 no such user"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        self.messages.append((envelope.mail_from, list(envelope.rcpt_tos), envelope.content))
        return "250 queued"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)  # noqa: E731
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=Fixture CA",
        "-keyout", str(d / "ca.key"), "-out", str(d / "ca.pem"),
        "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", str(d / "srv.key"),
        "-out", str(d / "srv.csr"))
    (d / "ext.cnf").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\n")
    run("openssl", "x509", "-req", "-in", str(d / "srv.csr"), "-CA", str(d / "ca.pem"), "-CAkey", str(d / "ca.key"),
        "-CAcreateserial", "-days", "2", "-out", str(d / "srv.pem"), "-extfile", str(d / "ext.cnf"))
    return d


def server_ctx(certs):
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(certs / "srv.pem", certs / "srv.key")
    return ctx


def client_ctx(certs):
    ctx = ssl.create_default_context(cafile=str(certs / "ca.pem"))
    return ctx


@pytest.fixture()
def starttls_server(certs):
    h = Handler()
    port = _free_port()
    c = Controller(h, hostname="127.0.0.1", port=port, tls_context=server_ctx(certs), require_starttls=True)
    c.start()
    yield h, port
    c.stop()


@pytest.fixture()
def plain_server():
    h = Handler()
    port = _free_port()
    c = Controller(h, hostname="127.0.0.1", port=port)  # no STARTTLS offered
    c.start()
    yield h, port
    c.stop()


def msg(to):
    return build_message(sender_name="Playce Tech", sender_address="n@example.test", reply_to=None, to=to,
                         message_id="<fixture@example.test>", mail=RenderedMail("S", "<p>x</p>", "x"),
                         unsubscribe_url=None)


def t(port, ctx, host="localhost"):
    return SmtpRelayTransport(host=host, port=port, tls_mode="starttls", ssl_context=ctx, timeout=5)


def test_starttls_accepted(starttls_server, certs):
    h, port = starttls_server
    r = t(port, client_ctx(certs)).send(msg("a@example.test"), "n@example.test", "a@example.test")
    assert r.outcome == ACCEPTED
    assert h.messages[0][1] == ["a@example.test"]


def test_temporary_and_permanent_codes(starttls_server, certs):
    _, port = starttls_server
    assert t(port, client_ctx(certs)).send(msg("temp@example.test"), "n@example.test", "temp@example.test").outcome == TEMPORARY
    r = t(port, client_ctx(certs)).send(msg("perm@example.test"), "n@example.test", "perm@example.test")
    assert r.outcome == PERMANENT and r.smtp_code == 550


def test_untrusted_cert_fails_without_plaintext_fallback(starttls_server):
    h, port = starttls_server
    r = t(port, ssl.create_default_context()).send(msg("a@example.test"), "n@example.test", "a@example.test")
    assert r.outcome == PERMANENT and "TLS" in r.error
    assert h.messages == []


def test_ip_san_ok_and_weakened_context_refused(starttls_server, certs):
    _, port = starttls_server
    tr = t(port, client_ctx(certs), host="127.0.0.1")
    assert tr.send(msg("a@example.test"), "n@example.test", "a@example.test").outcome == ACCEPTED  # IP SAN ok
    bad = client_ctx(certs)
    tr2 = SmtpRelayTransport(host="localhost", port=port, tls_mode="starttls", ssl_context=bad, timeout=5)
    bad.check_hostname = False
    assert tr2.send(msg("a@example.test"), "n@example.test", "a@example.test").outcome == PERMANENT  # weakened ctx refused


def test_server_without_starttls_is_refused(plain_server, certs):
    h, port = plain_server
    r = t(port, client_ctx(certs)).send(msg("a@example.test"), "n@example.test", "a@example.test")
    assert r.outcome == PERMANENT and "STARTTLS" in r.error
    assert h.messages == []


def test_connection_refused_is_temporary(certs):
    r = t(_free_port(), client_ctx(certs)).send(msg("a@example.test"), "n@example.test", "a@example.test")
    assert r.outcome == TEMPORARY


def test_disconnect_after_data_is_unknown(certs):
    """Fake server that accepts the envelope then drops the connection during DATA."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    sctx = server_ctx(certs)

    def serve():
        conn, _ = srv.accept()
        f = conn.makefile("rwb")
        w = lambda s: (f.write(s.encode() + b"\r\n"), f.flush())  # noqa: E731
        w("220 fixture")
        f.readline(); w("250-fixture"); w("250 STARTTLS")
        f.readline(); w("220 go ahead")
        tls = sctx.wrap_socket(conn, server_side=True)
        g = tls.makefile("rwb")
        w2 = lambda s: (g.write(s.encode() + b"\r\n"), g.flush())  # noqa: E731
        g.readline(); w2("250 fixture")
        g.readline(); w2("250 ok")          # MAIL
        g.readline(); w2("250 ok")          # RCPT
        g.readline(); w2("354 send data")   # DATA
        g.readline()
        tls.close()                         # drop mid-DATA
        srv.close()

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    r = t(port, client_ctx(certs), host="127.0.0.1").send(msg("a@example.test"), "n@example.test", "a@example.test")
    th.join(5)
    assert r.outcome == UNKNOWN
