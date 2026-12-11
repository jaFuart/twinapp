"""Serve disposable QA forms over TLS on emulator host loopback."""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl
from threading import Lock
from urllib.parse import parse_qs, urlsplit


class Fixture(BaseHTTPRequestHandler):
    registration_digests = {}
    digest_lock = Lock()

    def do_POST(self):
        if self.path != "/registration-check":
            self.send_error(404)
            return
        if (self.headers.get("Origin") != "https://" + self.headers.get("Host", "")
                or self.headers.get_content_type() != "application/json"):
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 320:
                raise ValueError()
            payload = json.loads(self.rfile.read(length))
            run, digest, stage = payload["run"], payload["digest"], payload["stage"]
            if (not re.fullmatch(r"[a-f0-9]{16}", run) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                    or stage not in ("register", "repeat", "login")):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        with self.digest_lock:
            if stage == "register" and run not in self.registration_digests:
                if len(self.registration_digests) >= 128:
                    self.registration_digests.pop(next(iter(self.registration_digests)))
                self.registration_digests[run] = digest
            matches = self.registration_digests.get(run) == digest
        self.send_response(204 if matches else 409)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        routes = {"/login": ("login.html", "text/html; charset=utf-8"),
                  "/register": ("register.html", "text/html; charset=utf-8"),
                  "/reset-password": ("register.html", "text/html; charset=utf-8"),
                  "/verify.js": ("verify.js", "text/javascript; charset=utf-8")}
        url = urlsplit(self.path)
        path = url.path
        if path == "/signed-in":
            body = b"<!doctype html><title>Login verified</title><h1>Login verified</h1>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        asset = routes.get(path)
        if asset is None:
            self.send_error(404)
            return
        filename, mime = asset
        body = (Path(__file__).parent / filename).read_bytes()
        if filename == "register.html":
            scenario = parse_qs(url.query).get("scenario", [""])[0]
            if path == "/reset-password":
                body = body.replace(b'method="post" action="/register"', b'method="get" action="/reset-password"')
            elif scenario == "short":
                body = body.replace(b'id="username"', b'id="username" maxlength="8"')
            elif scenario == "readonly":
                body = body.replace(b'id="username"', b'id="username" readonly')
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cert", required=True)
    cli.add_argument("--key", required=True)
    cli.add_argument("--port", type=int, default=443)
    args = cli.parse_args()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.cert, args.key)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Fixture)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
