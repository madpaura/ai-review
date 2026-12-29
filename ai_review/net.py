"""Outgoing connections. Every client trusts the public authorities, this machine's own store, and the certificates added in the dashboard."""
from __future__ import annotations

import hashlib
import os
import re
import ssl
from pathlib import Path

import certifi
import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from sqlalchemy import select

from .config import settings
from .db import Certificate, session

PEM = re.compile(r"-----BEGIN (?:TRUSTED |X509 )?CERTIFICATE-----.+?-----END (?:TRUSTED |X509 )?CERTIFICATE-----", re.S)
_contexts: dict[str, ssl.SSLContext] = {}


def added() -> str:
    with session() as s:
        return "\n".join(s.scalars(select(Certificate.pem).order_by(Certificate.id)))


def context(verify: bool = True) -> ssl.SSLContext:
    extra = added() if verify else ""
    key = hashlib.sha256(extra.encode()).hexdigest() if verify else "off"
    if key not in _contexts:
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cafile=certifi.where())
        # Newer Python versions reject company authorities whose certificates miss optional fields. Browsers and curl accept them.
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN  # a server's own certificate can be trusted without its authority
        if extra:
            ctx.load_verify_locations(cadata=extra)
        if not verify:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        _contexts[key] = ctx
    return _contexts[key]


def client(verify: bool = True, **kw) -> httpx.Client:
    return httpx.Client(verify=context(verify), **kw)


def bundle() -> Path | None:
    """The same trust as one file, for git. None if nothing was added, so git keeps its own default."""
    extra = added()
    if not extra:
        return None
    f = settings.data_dir / "ca" / f"{hashlib.sha256(extra.encode()).hexdigest()[:16]}.pem"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        system = os.environ.get("GIT_SSL_CAINFO") or ssl.get_default_verify_paths().cafile or "/etc/ssl/certs/ca-certificates.crt"
        parts = [Path(p).read_text("utf-8", "replace") for p in (system, certifi.where()) if p and Path(p).is_file()]
        tmp = f.with_suffix(f".{os.getpid()}")
        tmp.write_text("\n".join([*parts, extra, ""]))
        tmp.replace(f)
    return f


# ---- what went wrong, in words ---------------------------------------------------------------

def explain(e: BaseException | str) -> tuple[str, str]:
    """(kind, advice) for a failed secure connection. Both are empty if the failure is something else."""
    text, seen = str(e), e if isinstance(e, BaseException) else None
    for _ in range(10):
        if seen is None:
            break
        text += f" {seen}"
        seen = seen.__cause__ or seen.__context__
    t = text.lower()
    if not re.search(r"ssl|certificate|tls", t):
        return "", ""
    if "wrong_version_number" in t or "wrong version number" in t or "record layer failure" in t or "packet length too long" in t:
        return "plain", "The server does not use encryption on this port. Start the address with http:// instead of https://, or use the port that has HTTPS."
    if "hostname mismatch" in t or "ip address mismatch" in t or "not valid for" in t or "no alternative certificate subject name" in t or "does not match target host" in t:
        return "name", "The server's certificate was made for another name. Use the name that is in the certificate as the address."
    if "has expired" in t or "not yet valid" in t:
        return "expired", "The server's certificate is out of date, or the clock on this machine is wrong. The certificate must be renewed on the server."
    if "unsupported_protocol" in t or "unsupported protocol" in t or "protocol version" in t:
        return "old", "The server only offers an old version of TLS that is no longer safe. It needs TLS 1.2 or newer."
    if "unable to get" in t or "self-signed" in t or "self signed" in t or "certificate verify failed" in t or "certificate verification failed" in t or "certificate problem" in t:
        return "unknown", "The server's certificate comes from an authority that ai-review does not know, such as your company's own. Add it under Server settings, Certificates."
    return "other", "The secure connection failed."


def reason(e: BaseException) -> str:
    """The advice first, then what the library said."""
    _, advice = explain(e)
    said = str(e.__cause__ or e) or type(e).__name__
    return f"{advice} ({said[:200]})" if advice else str(e) or type(e).__name__


# ---- certificates ----------------------------------------------------------------------------

def describe(cert: x509.Certificate) -> dict:
    name = lambda n: next((a.value for oid in (x509.NameOID.COMMON_NAME, x509.NameOID.ORGANIZATION_NAME) for a in n.get_attributes_for_oid(oid)), n.rfc4514_string())  # noqa: E731
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [*san.get_values_for_type(x509.DNSName), *map(str, san.get_values_for_type(x509.IPAddress))]
    except (x509.ExtensionNotFound, ValueError):
        names = []
    return {"subject": str(name(cert.subject)), "issuer": str(name(cert.issuer)), "own": cert.subject == cert.issuer, "names": names[:10],
            "expires": cert.not_valid_after_utc.replace(tzinfo=None), "fingerprint": cert.fingerprint(hashes.SHA256()).hex(":").upper()}


def read_pem(text: str) -> list[x509.Certificate]:
    found = [x509.load_pem_x509_certificate(m.group().encode()) for m in PEM.finditer(text)]
    if not found:
        raise ValueError("No certificate found. It must be PEM text that starts with -----BEGIN CERTIFICATE-----.")
    return found


def to_pem(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def presented(url: str) -> list[x509.Certificate]:
    """The certificates a server shows, its own first. Nothing is checked, and nothing but an empty request is sent."""
    u = httpx.URL(url)
    if u.scheme != "https" or not u.host:
        raise ValueError("The address must start with https://")
    with client(verify=False, timeout=15) as c, c.stream("GET", u.copy_with(raw_path=b"/")) as r:
        tls = r.extensions["network_stream"].get_extra_info("ssl_object")
        chain = getattr(tls, "get_unverified_chain", None) or getattr(getattr(tls, "_sslobj", None), "get_unverified_chain", None)
        raw = chain() if chain else [tls.getpeercert(True)]
    return [x509.load_der_x509_certificate(c if isinstance(c, bytes) else ssl.PEM_cert_to_DER_cert(c.public_bytes())) for c in raw]
