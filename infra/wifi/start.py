"""Publish the Android API on one local Wi-Fi address and print its TLS pairing string."""
import argparse
from contextlib import contextmanager
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STATE = ROOT / ".local" / "wifi"
NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
COMPOSE = ["docker", "compose", "-p", "ukrytie-local", "-f", "compose.yaml", "-f", "compose.wifi.yaml"]


@contextmanager
def exclusive():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "operation.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0, 2)
            if lock.tell() == 0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def docker(args, env=None, capture=False):
    return subprocess.run(args, cwd=ROOT, env=env, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def host_port(ip, port):
    return ip if port == 443 else f"{ip}:{port}"


def prepare(ip, port, uid, gid):
    tls = STATE / ip
    tls.mkdir(mode=0o700, exist_ok=True)
    docker(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", f"{uid}:{gid}", "-v", f"{tls}:/tls",
            "-v", f"{HERE / 'certificate.py'}:/issue.py:ro",
            "--entrypoint", "python", "ukrytie-local-api:latest", "-IB", "/issue.py", ip])
    pem = (tls / "server.crt").read_text(encoding="ascii")
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    template = (HERE / "nginx.conf.template").read_text(encoding="utf-8")
    config = template.replace("__AUTHORITY__", host_port(ip, port)).encode()
    name = hashlib.sha256(config).hexdigest() + ".conf"
    config_path = STATE / name
    if not config_path.exists() or config_path.read_bytes() != config:
        config_path.write_bytes(config)
    return tls, pin, config_path


def verify(ip, port, certificate, pin):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(certificate))
    for attempt in range(20):
        client = http.client.HTTPSConnection(ip, port, context=context, timeout=2)
        try:
            client.connect()
            peer = client.sock.getpeercert(binary_form=True)
            if hashlib.sha256(peer).hexdigest() != pin:
                raise ValueError("Шлюз ответил другим сертификатом.")
            client.request("GET", "/api/v1/health/ready")
            response = client.getresponse()
            if response.status == 200 and json.loads(response.read(4096)).get("ok") is True:
                return
            raise OSError(f"API вернул HTTP {response.status}")
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, http.client.HTTPException):
            if attempt == 19:
                raise
            time.sleep(0.5)
        finally:
            client.close()


def environment(ip, port, uid, gid, tls, pin, config):
    return {**os.environ, "UKRYTIE_WIFI_IP": ip, "UKRYTIE_WIFI_PORT": str(port),
            "UKRYTIE_WIFI_UID": str(uid), "UKRYTIE_WIFI_GID": str(gid),
            "UKRYTIE_WIFI_TLS": str(tls), "UKRYTIE_WIFI_CERT_SHA256": pin,
            "UKRYTIE_WIFI_CONFIG": str(config)}


def qr_writer(path):
    if path.suffix.lower() != ".png" or not path.parent.is_dir():
        raise ValueError("Для --qr укажите файл .png в существующей папке.")
    try:
        import qrcode
        from qrcode.image.pil import PilImage
    except ImportError as error:
        raise ValueError('Для --qr установите пакет командой python -m pip install "qrcode[pil]".') from error

    def save(link):
        image = qrcode.make(link, image_factory=PilImage)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
        try:
            image.save(tmp, format="PNG")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return save


def run(args):
    uid = os.getuid() if hasattr(os, "getuid") else 101
    gid = os.getgid() if hasattr(os, "getgid") else 101
    save_qr = qr_writer(args.qr) if args.qr else None
    with exclusive():
        if args.stop:
            # Compose requires a complete model to select a service for 'stop'.
            env = environment("127.0.0.1", 8443, uid, gid, STATE, "stopped", HERE / "nginx.conf.template")
            docker([*COMPOSE, "stop", "wifi-gateway"], env)
            return
        ip = str(args.ip)
        if not any(args.ip in net for net in NETWORKS):
            raise ValueError("Укажите IPv4-адрес компьютера в домашней сети.")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as local:
            local.bind((ip, 0))
        tls, pin, config = prepare(ip, args.port, uid, gid)
        env = environment(ip, args.port, uid, gid, tls, pin, config)
        docker([*COMPOSE, "up", "-d", "--no-deps", "wifi-gateway"], env)
        published = docker([*COMPOSE, "port", "wifi-gateway", "8443"], env, capture=True).strip()
        if published != f"{ip}:{args.port}":
            docker([*COMPOSE, "stop", "wifi-gateway"], env)
            raise RuntimeError(f"Docker сообщил другую привязку порта: {published}. Шлюз остановлен.")
        verify(ip, args.port, tls / "server.crt", pin)
        pairing = f"https://{host_port(ip, args.port)}#{pin}"
        link = "twinapp://connect?url=" + quote(pairing, safe="")
        if save_qr:
            save_qr(link)
        print(pairing)
        print(link)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--ip", type=ipaddress.IPv4Address, help="локальный IPv4 компьютера")
    mode.add_argument("--stop", action="store_true", help="остановить Wi-Fi-шлюз")
    cli.add_argument("--port", type=int, default=8443)
    cli.add_argument("--qr", type=Path, help="сохранить QR подключения в файл PNG")
    args = cli.parse_args()
    if args.stop and args.qr:
        cli.error("--qr применяется вместе с --ip")
    if not 1 <= args.port <= 65535:
        cli.error("--port должен быть в диапазоне от 1 до 65535")
    try:
        run(args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"Не удалось настроить Wi-Fi: {error}")


if __name__ == "__main__":
    main()
