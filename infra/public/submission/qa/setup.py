"""Create local test certificates, destinations, and a mail route isolated from public MXs."""
import os
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
public = here.parents[1]
sys.path[:0] = [str(here.parent), str(public), str(public.parent / "staging")]

from configure import create
from create_cert import create as certificate
from prepare import provision_key


def main(directory):
    folder = directory.resolve()
    create(folder, "app.qa.example.org", "qa.example.org", "mx.qa.example.org", "", 587)
    env = folder / "public.env"
    text = env.read_text(encoding="utf-8").replace("PROVIDER_APPROVED=0", "PROVIDER_APPROVED=1")
    env.write_text(text.replace("PAUSE_OUTBOUND=1", "PAUSE_OUTBOUND=0")
                   .replace("PILOT_INVITES=1", "PILOT_INVITES=0"), encoding="utf-8")
    cert = folder / "test-cert"
    certificate(folder / "qa-ca", cert, "*.qa.example.org")
    (folder / "qa-ca").chmod(0o755)
    (folder / "qa-ca" / "ca.pem").chmod(0o644)
    for name in ("web-tls", "mx-tls", "collector-tls"):
        target = folder / name
        target.mkdir(exist_ok=True)
        shutil.copyfile(cert / "mailpit.pem", target / "fullchain.pem")
        shutil.copyfile(cert / "mailpit.key", target / "privkey.pem")
        (target / "fullchain.pem").chmod(0o644)
        (target / "privkey.pem").chmod(0o600)
    key = provision_key(folder)
    (folder / "test-dns.txt").write_text(f"twin1._domainkey.qa.example.org. 300 IN TXT {key}\n")
    template = (here.parent / "exim.conf.template").read_text()
    start, end = template.index("\ndirect:\n"), template.index("\nbegin transports")
    route = (
        "\nfixture:\n  driver = manualroute\n  domains = recipient.example.org\n"
        "  route_list = * sink.qa.example.org byname\n  transport = signed_smtp\n\n"
    )
    template = (template[:start] + route + template[end:]).replace("  dkim_domain =", "  port = 2526\n  dkim_domain =")
    (folder / "test-exim.template").write_text(template, encoding="utf-8")


if __name__ == "__main__":
    os.umask(0o077)
    main(Path(sys.argv[1]))
