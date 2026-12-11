"""Create local-only credentials and CA for compose.public.yaml + qa/compose.yaml."""
import shutil
import sys
from pathlib import Path

public = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(public))
sys.path.insert(0, str(public.parent / "staging"))
from configure import create
from create_cert import create as certificate

folder = Path(sys.argv[1]).resolve()
create(folder, "app.qa.example.org", "alias.qa.example.org", "mx.qa.example.org", "submit.qa.example.org", 1025)
env = folder / "public.env"
env.write_text(env.read_text(encoding="utf-8").replace("PROVIDER_APPROVED=0", "PROVIDER_APPROVED=1"), encoding="utf-8")
for name, value in (("smtp_username", "fixture"), ("smtp_password", "fixture-credential")):
    (folder / "secrets" / name).write_text(value, encoding="ascii")
cert = folder / "test-cert"
certificate(folder / "qa-ca", cert, "*.qa.example.org")
for directory in ("mx-tls", "web-tls", "collector-tls"):
    location = folder / directory
    location.mkdir(exist_ok=True)
    shutil.copyfile(cert / "mailpit.pem", location / "fullchain.pem")
    shutil.copyfile(cert / "mailpit.key", location / "privkey.pem")
    (location / "privkey.pem").chmod(0o600)

