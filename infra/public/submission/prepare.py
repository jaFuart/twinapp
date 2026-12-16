"""Provision an isolated, local submission service. Never print or replace credentials."""
import argparse
import base64
import ipaddress
import os
import re
import secrets
import stat
import subprocess
import tempfile
import textwrap
from pathlib import Path


def required_host(text, key):
    value = re.findall(rf"^{key}=([a-z0-9.-]+)$", text, re.M)
    if len(value) != 1 or len(value[0]) > 253 or "." not in value[0] or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in value[0].split(".")
    ):
        raise ValueError(f"Invalid {key} in public.env")
    return value[0]


def provision_key(base):
    target = base / "submission"
    if target.is_symlink():
        raise ValueError("Invalid submission directory")
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            stage = Path(tmp)
            (stage / "username").write_text("worker-" + secrets.token_hex(12) + "\n", encoding="ascii")
            (stage / "password").write_text(secrets.token_hex(32) + "\n", encoding="ascii")
            subprocess.run(["openssl", "genrsa", "-traditional", "-out", str(stage / "dkim.pem"), "2048"], check=True)
            for path in stage.iterdir():
                path.chmod(0o600)
            stage.rename(target)
    for path in (target, target / "username", target / "password", target / "dkim.pem"):
        info = path.lstat()
        check_type = stat.S_ISDIR if path == target else stat.S_ISREG
        if not check_type(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError(f"Check file type, owner and permissions on {path}")
    if not re.fullmatch(r"worker-[0-9a-f]{24}\n?", (target / "username").read_text(encoding="ascii")):
        raise ValueError("Invalid local SMTP account")
    if not re.fullmatch(r"[a-f0-9]{64}\n?", (target / "password").read_text(encoding="ascii")):
        raise ValueError("Invalid local SMTP password")
    pub = subprocess.check_output(["openssl", "rsa", "-in", str(target / "dkim.pem"), "-check",
                                   "-noout"], stdin=subprocess.DEVNULL)
    if b"RSA key ok" not in pub:
        raise ValueError("Invalid DKIM key")
    der = subprocess.check_output(["openssl", "pkey", "-in", str(target / "dkim.pem"), "-pubout",
                                   "-outform", "DER"], stdin=subprocess.DEVNULL)
    if len(der) < 294:
        raise ValueError("RSA keys must be at least 2048 bits")
    key = "v=DKIM1; k=rsa; p=" + base64.b64encode(der).decode("ascii")
    return " ".join(f'"{chunk}"' for chunk in textwrap.wrap(key, 240, break_on_hyphens=False))


def prepare(directory, ip):
    base = directory.resolve(strict=True)
    env = (base / "public.env").read_text(encoding="utf-8")
    alias = required_host(env, "UKRYTIE_ALIAS_DOMAIN")
    mx = required_host(env, "UKRYTIE_MX_HOST")
    if not ip.is_global or ip.is_multicast or not mx.endswith("." + alias):
        raise ValueError("Use the public IPv4 address and an MX inside the alias domain")
    target = base / "submission"
    txt = provision_key(base)
    records = [
        f"; Review existing records before publishing. PTR for {ip} -> {mx}.",
        f"{mx}. 300 IN A {ip}",
        *(f"{prefix}{alias}. 300 IN MX 10 {mx}." for prefix in ("", "notify.", "bounce.")),
        *(f'{name}. 300 IN TXT "v=spf1 ip4:{ip} -all"'
          for name in (alias, f"notify.{alias}", f"bounce.{alias}", mx)),
        f'twin1._domainkey.{alias}. 300 IN TXT {txt}',
        f'_dmarc.{alias}. 300 IN TXT "v=DMARC1; p=none; adkim=r; aspf=r"',
    ]
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=target, delete=False) as out:
        out.write("\n".join(records) + "\n")
    Path(out.name).replace(target / "dns.txt")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Provision credentials and prepare public DNS records")
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--ipv4", type=ipaddress.IPv4Address, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    prepare(args.directory, args.ipv4)
    print("Prepared submission/dns.txt. The current mail mode has not changed.")
