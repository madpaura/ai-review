"""Real TLS servers with a private authority: what is refused, why, and that trusting the authority fixes each client."""
import datetime as dt
import http.server
import ipaddress
import json
import ssl
import subprocess
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import delete

from ai_review import api, net
from ai_review.db import Certificate, ServerSettings, session
from ai_review.gitops import GitError, git

NOW = dt.datetime.now(dt.UTC)


def issue(name, signer=None, ca=False, san=None, end=30):
    """A certificate as many companies make them: no key identifiers, basic constraints not critical."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    b = (x509.CertificateBuilder().subject_name(subject).issuer_name(signer[0].subject if signer else subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(NOW - dt.timedelta(days=60)).not_valid_after(NOW + dt.timedelta(days=end)).add_extension(x509.BasicConstraints(ca, None), critical=False))
    if san:
        b = b.add_extension(x509.SubjectAlternativeName(san), critical=False)
    return b.sign(signer[1] if signer else key, hashes.SHA256()), key


LOCAL = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]


class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, d):
        raw = json.dumps(d).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self): self.send({"displayName": "Review Bot"})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send({"model": "m", "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}], "usage": {}})


@pytest.fixture
def serve(tmp_path):
    running = []

    def start(pair=None):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        if pair:
            f = tmp_path / f"{len(running)}.pem"
            f.write_bytes(pair[0].public_bytes(serialization.Encoding.PEM) + pair[1].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(f)
            s.socket = ctx.wrap_socket(s.socket, server_side=True)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        running.append(s)
        return f"https://127.0.0.1:{s.server_port}"
    yield start
    for s in running:
        s.shutdown()


@pytest.fixture
def c():
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        c.post("/api/login", json={"name": "admin", "password": "test-password"})
        yield c
    with session() as s:
        s.execute(delete(Certificate))
        if row := s.get(ServerSettings, 1):
            s.delete(row)


@pytest.fixture(scope="module")
def ca():
    return issue("Acme Internal CA", ca=True)


def check(c, url, **kw):
    assert c.put("/api/llm", json={"settings": {"provider": "compatible", "model": "m", "base_url": url + "/v1", **kw}, "key": "k"}).status_code == 200
    return c.post("/api/llm/test").json()


@pytest.mark.parametrize("provider", ["anthropic", "openai", "compatible"])
def test_private_authority(c, serve, ca, provider):
    url = serve(issue("llm", ca, san=LOCAL))
    r = check(c, url, provider=provider)
    assert not r["ok"] and r["tls"] == "unknown" and "Server settings, Certificates" in r["message"]
    assert c.post("/api/certificates", json={"pem": net.to_pem(ca[0])}).status_code == 200
    r = check(c, url, provider=provider)
    if provider == "compatible":
        assert r["ok"], r
    else:  # the stand-in does not speak these formats, but it was reached
        assert "tls" not in r and ("format" in r["message"] or "like a model API" in r["message"])
    [held] = c.get("/api/certificates").json()
    assert held["subject"] == "Acme Internal CA" and held["own"]
    c.delete(f"/api/certificates/{held['id']}")
    assert check(c, url, provider=provider)["tls"] == "unknown"


def test_what_is_wrong_is_named(c, serve, ca):
    c.post("/api/certificates", json={"pem": net.to_pem(ca[0])})
    assert check(c, serve(issue("llm", ca, san=[x509.DNSName("other.example")])))["tls"] == "name"
    assert check(c, serve(issue("llm", ca, san=LOCAL, end=-1)))["tls"] == "expired"
    r = check(c, serve())
    assert r["tls"] == "plain" and "http://" in r["message"]


def test_check_can_be_turned_off_for_the_model_only(c, serve, ca):
    url = serve(issue("llm", ca, san=LOCAL))
    assert check(c, url, check_certificate=False)["ok"]
    p = c.post("/api/projects", json={"name": "T", "provider": "github", "repo": "a/b", "settings": {"api_url": url, "knowledge": {"jira_url": url}}, "secrets": {"token": "t", "jira_token": "t"}}).json()
    test = lambda: {x["name"]: x for x in c.post(f"/api/projects/{p['id']}/test").json()}  # noqa: E731
    got = test()
    assert got["Code host"]["tls"] == got["Jira"]["tls"] == "unknown"
    c.post("/api/certificates", json={"pem": net.to_pem(ca[0])})
    got = test()
    assert got["Jira"]["ok"] and "tls" not in got["Code host"]  # reached, though it is no Git host


def test_trusting_the_shown_certificate(c, serve, ca):
    own = issue("box", san=LOCAL)
    url = serve(own)
    [shown] = c.post("/api/certificates/show", json={"url": url + "/v1"}).json()
    assert shown["subject"] == "box" and "127.0.0.1" in shown["names"] and shown["fingerprint"] == own[0].fingerprint(hashes.SHA256()).hex(":").upper()
    c.post("/api/certificates", json={"pem": shown["pem"]})
    c.post("/api/certificates", json={"pem": shown["pem"]})
    assert len(c.get("/api/certificates").json()) == 1 and check(c, url)["ok"]
    assert check(c, serve(issue("box", san=LOCAL)))["tls"] == "unknown"  # another certificate of the same name


def test_refused_input(c, serve):
    key = "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----"
    for pem in ("hello", key, "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----"):
        assert c.post("/api/certificates", json={"pem": pem}).status_code == 422
    assert "http://" in c.post("/api/certificates/show", json={"url": serve()}).json()["detail"]
    assert c.post("/api/certificates/show", json={"url": "http://x"}).status_code == 422


def test_git_uses_the_same_trust(c, serve, ca):
    url = serve(issue("git", ca, san=LOCAL))
    with pytest.raises(GitError) as e:
        git(["ls-remote", url + "/a/b.git"])
    assert net.explain(e.value)[0] == "unknown"
    c.post("/api/certificates", json={"pem": net.to_pem(ca[0])})
    git(["ls-remote", url + "/a/b.git"])  # reached, and empty
    assert subprocess.run(["openssl", "crl2pkcs7", "-nocrl", "-certfile", str(net.bundle())], capture_output=True).returncode == 0
    assert net.bundle().read_text().count("BEGIN CERTIFICATE") > 100  # public ones stay trusted
