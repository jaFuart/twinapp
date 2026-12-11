"""Issue a private TLS identity for one LAN address inside the local API image."""
import ipaddress
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(data)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def ensure(ip, directory):
    os.umask(0o077)
    key_path = directory / "server.pem"
    cert_path = directory / "server.crt"
    now = datetime.now(timezone.utc)
    if key_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    else:
        if cert_path.exists():
            raise RuntimeError("The private key is missing beside the existing certificate.")
        key = ec.generate_private_key(ec.SECP256R1())
        atomic_write(key_path, key.private_bytes(serialization.Encoding.PEM,
                     serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    if cert_path.exists():
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        if cert.public_key().public_numbers() != key.public_key().public_numbers() or (
                sans.value.get_values_for_type(x509.IPAddress) != [ip]):
            raise RuntimeError("The saved certificate does not match the key or LAN address.")
        if cert.not_valid_before_utc > now:
            raise RuntimeError("The certificate is not yet valid. Check the computer clock.")
        if cert.not_valid_after_utc > now:
            return
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ukrytie Wi-Fi")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, None, None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    atomic_write(cert_path, cert.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    ensure(ipaddress.IPv4Address(sys.argv[1]), Path("/tls"))
