from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import socket
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def get_all_ipv4_addresses() -> list[str]:
    ips = {"127.0.0.1"}
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ips)


def ensure_tls_credentials(
    cert_path: str | None = None,
    key_path: str | None = None,
    cert_dir: str | Path | None = None,
) -> tuple[Path, Path, bool]:
    """Load existing TLS cert/key or generate and cache a self-signed X.509 certificate."""
    if cert_path and key_path:
        return Path(cert_path), Path(key_path), False

    if cert_dir:
        target_dir = Path(cert_dir)
    elif getattr(sys, "frozen", False):
        target_dir = Path(sys.executable).resolve().parent / ".certs"
    else:
        target_dir = Path(__file__).resolve().parent.parent / ".certs"
    c_path = target_dir / "cert.pem"
    k_path = target_dir / "key.pem"

    if c_path.exists() and k_path.exists():
        return c_path, k_path, False

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    san_list: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.DNSName(socket.gethostname()),
    ]
    for ip_str in get_all_ipv4_addresses():
        try:
            san_list.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
        except ValueError:
            pass

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "LoomCode Self-Signed"),
    ])

    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(san_list), critical=False)
        .sign(key, hashes.SHA256())
    )

    target_dir.mkdir(parents=True, exist_ok=True)
    c_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return c_path, k_path, True
