"""Self-signed TLS certificate for the dashboard (until a CA-issued one is installed)."""

from __future__ import annotations

import datetime as dt
import ipaddress
import socket
from pathlib import Path


def ensure_self_signed(cert: Path, key: Path, hostnames: list[str]) -> bool:
    """Create cert/key if missing. Returns True if a new pair was written."""
    if cert.exists() and key.exists():
        return False
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    cert.parent.mkdir(parents=True, exist_ok=True)
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0])])
    sans = []
    for h in hostnames:
        try:
            sans.append(x509.IPAddress(ipaddress.ip_address(h)))
        except ValueError:
            sans.append(x509.DNSName(h))
    now = dt.datetime.now(dt.timezone.utc)
    c = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(k.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(k, hashes.SHA256())
    )
    key.write_bytes(
        k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return True


def default_hostnames() -> list[str]:
    fqdn = socket.getfqdn()
    names = [n for n in ["sentinel.ijs.si", fqdn, socket.gethostname(), "localhost"] if n]
    try:
        names.append(socket.gethostbyname("sentinel.ijs.si"))
    except OSError:
        pass
    names.append("127.0.0.1")
    return list(dict.fromkeys(names))
