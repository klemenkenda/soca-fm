"""Let's Encrypt certificate for the dashboard (ACME HTTP-01, answered by the dashboard).

  python -m soca_fm.dashboard.acme_cert --domain sentinel.ijs.si [--staging]

The running dashboard serves /.well-known/acme-challenge/<token> from
data/dashboard/acme/challenges/, so port 80 must be reachable from the internet.
The account key and registration are kept in data/dashboard/acme/ (no e-mail is
registered). The issued chain and key are written to data/dashboard/tls/ — the
files the dashboard's HTTPS listener loads; the dashboard reloads them itself.
--staging uses Let's Encrypt's test CA (untrusted certificates, generous limits)
and writes to tls-staging/ so a working production certificate is never replaced.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path

from ..ingest.common import DATA_DIR

ACME_DIR = DATA_DIR / "dashboard" / "acme"
CHALLENGES = ACME_DIR / "challenges"
TLS_DIR = DATA_DIR / "dashboard" / "tls"
PROD = "https://acme-v02.api.letsencrypt.org/directory"
STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"
log = logging.getLogger("soca_fm.dashboard.acme")


def _client(directory_url: str, account_dir: Path):
    import josepy as jose
    from acme import client, messages
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    account_dir.mkdir(parents=True, exist_ok=True)
    key_file, reg_file = account_dir / "account_key.pem", account_dir / "registration.json"
    if key_file.exists():
        pk = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    else:
        pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key_file.write_bytes(
            pk.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    jwk = jose.JWKRSA(key=pk)
    net = client.ClientNetwork(jwk, user_agent="soca-fm-dashboard")
    directory = client.ClientV2.get_directory(directory_url, net)
    acme = client.ClientV2(directory, net=net)
    if reg_file.exists():
        net.account = messages.RegistrationResource.json_loads(reg_file.read_text())
    else:
        regr = acme.new_account(messages.NewRegistration.from_data(terms_of_service_agreed=True))
        reg_file.write_text(regr.json_dumps())
        log.info("registered ACME account %s", regr.uri)
    return acme, jwk


def issue(domain: str, staging: bool = False) -> Path:
    from acme import challenges, crypto_util
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    acme, jwk = _client(STAGING if staging else PROD, ACME_DIR / ("staging" if staging else "prod"))
    key = ec.generate_private_key(ec.SECP256R1())
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    order = acme.new_order(crypto_util.make_csr(key_pem, [domain]))
    CHALLENGES.mkdir(parents=True, exist_ok=True)
    written = []
    for authz in order.authorizations:
        ch = next(c for c in authz.body.challenges if isinstance(c.chall, challenges.HTTP01))
        response, validation = ch.response_and_validation(jwk)
        f = CHALLENGES / ch.chall.encode("token")
        f.write_text(validation)
        written.append(f)
        acme.answer_challenge(ch, response)
        log.info("answered HTTP-01 challenge for %s", authz.body.identifier.value)
    try:
        done = acme.poll_and_finalize(order, deadline=dt.datetime.now() + dt.timedelta(seconds=180))
    finally:
        for f in written:
            f.unlink(missing_ok=True)
    out = TLS_DIR.with_name("tls-staging") if staging else TLS_DIR
    out.mkdir(parents=True, exist_ok=True)
    for name, data in (("key.pem.new", key_pem), ("cert.pem.new", done.fullchain_pem.encode())):
        (out / name).write_bytes(data)
    (out / "key.pem.new").replace(out / "key.pem")
    (out / "cert.pem.new").replace(out / "cert.pem")
    (out / "issuer.json").write_text(
        json.dumps(
            {
                "ca": "letsencrypt-staging" if staging else "letsencrypt",
                "domain": domain,
                "issued": dt.datetime.now().isoformat(),
            }
        )
    )
    log.info("certificate written to %s", out / "cert.pem")
    return out / "cert.pem"


def days_left(cert: Path) -> float | None:
    from cryptography import x509

    if not cert.exists():
        return None
    c = x509.load_pem_x509_certificate(cert.read_bytes())
    end = c.not_valid_after_utc
    return (end - dt.datetime.now(dt.timezone.utc)).total_seconds() / 86400


def is_acme_cert() -> bool:
    p = TLS_DIR / "issuer.json"
    return p.exists() and json.loads(p.read_text()).get("ca") == "letsencrypt"


def main(argv=None):
    p = argparse.ArgumentParser(description="Request a Let's Encrypt certificate for the dashboard")
    p.add_argument("--domain", default="sentinel.ijs.si")
    p.add_argument("--staging", action="store_true", help="use the Let's Encrypt test CA")
    a = p.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"
    )
    issue(a.domain, a.staging)


if __name__ == "__main__":
    main()
