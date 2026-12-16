"""Generate short-lived certificates for the isolated SMTP collector."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def create(ca_dir, server_dir, host="mailpit"):
    ca_dir, server_dir = Path(ca_dir), Path(server_dir)
    ca_dir.mkdir(exist_ok=True, parents=True)
    server_dir.mkdir(exist_ok=True, parents=True)
    keypath = server_dir / "mailpit.key"
    certpath = server_dir / "mailpit.pem"
    capath = ca_dir / "ca.pem"
    stamp = datetime.now(timezone.utc)
    if keypath.exists() and certpath.exists() and capath.exists():
        old = x509.load_pem_x509_certificate(certpath.read_bytes())
        if (old.not_valid_after_utc > stamp + timedelta(days=1)
                and any(isinstance(ext.value, x509.AuthorityKeyIdentifier) for ext in old.extensions)):
            return
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    authority = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Twin staging CA")])
    hostname = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    base = x509.CertificateBuilder().not_valid_before(stamp - timedelta(minutes=5)).not_valid_after(stamp + timedelta(days=30))
    ca = (base.serial_number(x509.random_serial_number()).subject_name(authority).issuer_name(authority)
          .public_key(ca_key.public_key()).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                        data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                        crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    leaf = (base.serial_number(x509.random_serial_number()).subject_name(hostname).issuer_name(authority)
            .public_key(key.public_key()).add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    capath.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    certpath.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    keypath.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    keypath.chmod(0o600)
    # Mailpit's container runs with UID 1000. Only its container receives this private mount.
    if server_dir == Path("/server-tls"):
        import os
        os.chown(keypath, 1000, 1000)


if __name__ == "__main__":
    create("/ca", "/server-tls")
