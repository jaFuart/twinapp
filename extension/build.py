"""Package the unpacked MV3 extension with a pinned first-party API origin."""
import argparse
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SOURCE = Path(__file__).resolve().parent
DEV = "http://localhost:8080"
RUNTIME = (
    "manifest.json", "config.js", "background.js", "login-form-port.js", "save-offers.js", "forms.js", "save-form.js", "popup.html",
    "vault-crypto.js", "master-key.js", "vault-access.js", "vault-prompt.js",
    "registration-flow.js", "registration-form.js", "registration-generator.js",
    "registration-mail.js", "email-code-form.js", "registration-code-panel.js",
    "popup.css", "popup.js", "icon-48.png", "icon-128.png",
)


def canonical_origin(value):
    if value == DEV:
        return DEV
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or any(char.isspace() for char in value)):
        raise ValueError("Укажите HTTPS origin кабинета или http://localhost:8080")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host):
        raise ValueError("Нужен домен кабинета")
    if len(host) > 253 or any(len(label) > 63 or label.startswith("-") or label.endswith("-") for label in host.split(".")):
        raise ValueError("Неверное имя домена")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("Нужен домен кабинета")
    port = parsed.port
    if port == 0:
        raise ValueError("Неверный порт кабинета")
    return "https://" + host + (f":{port}" if port and port != 443 else "")


def files(origin):
    content = {name: (SOURCE / name).read_bytes() for name in RUNTIME}
    manifest = json.loads(content["manifest.json"])
    server = urlsplit(origin)
    manifest["host_permissions"] = [f"{server.scheme}://{server.hostname}/*"]
    manifest["content_security_policy"]["extension_pages"] = (
        "script-src 'self'; object-src 'none'; connect-src " + origin
    )
    if origin != DEV:
        manifest["content_scripts"][0]["matches"] = ["https://*/*"]
        manifest["content_scripts"][0]["exclude_matches"] = [f"https://{server.hostname}/*"]
    config = {"serviceOrigin": origin, "demoOrigin": "http://shop.localhost:8091" if origin == DEV else None}
    content["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    content["config.js"] = ("globalThis.UKRYTIE_CONFIG = Object.freeze("
                            + json.dumps(config, ensure_ascii=False, indent=2) + ");\n").encode()
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default=DEV)
    out = parser.add_mutually_exclusive_group(required=True)
    out.add_argument("--zip", type=Path)
    out.add_argument("--directory", type=Path)
    args = parser.parse_args()
    try:
        origin = canonical_origin(args.origin)
    except (ValueError, UnicodeError) as error:
        parser.error(str(error))
    content = files(origin)
    if args.directory:
        if args.directory.exists() and any(args.directory.iterdir()):
            parser.error("Для распаковки нужен пустой каталог")
        args.directory.mkdir(parents=True, exist_ok=True)
        for name, data in content.items():
            (args.directory / name).write_bytes(data)
    else:
        args.zip.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(args.zip, "w") as archive:
            for name, data in content.items():
                entry = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                entry.external_attr = 0o644 << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    print(f"Chromium MV3: {origin}")


if __name__ == "__main__":
    main()

