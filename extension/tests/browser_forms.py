"""Exercise an installed MV3 extension with a synthetic loopback API and local HTML fixtures."""
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase

from playwright.sync_api import expect, sync_playwright


class Backend(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>Local approval fixture</title><p>Permission confirmation</p>")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Origin"] == "chrome-extension://honjpchgkgnglpodnnkeibokcmeooiag"
        assert not self.headers.get("Cookie")
        route = self.path.removeprefix("/api/v1/extension")
        self.server.requests.append((route, body))
        if route == "/pair/start":
            data = dict(device_secret="local-only-fixture-key", user_code="ABCDEF-BCDEFG", expires_in=300, interval=2)
        elif route == "/pair/exchange":
            assert body == {"device_secret": "local-only-fixture-key"}
            polls = sum(path == "/pair/exchange" for path, _ in self.server.requests)
            data = dict(status="pending") if polls == 1 else dict(status="linked", token="test-token")
        else:
            assert self.headers["Authorization"] == "Bearer test-token"
            assert body == {"origin": "https://store.example.test"}
            state = self.server.alias_state
            if route == "/site/create" and state == "absent":
                self.server.alias_state = state = "active"
            data = dict(site_host="store.example.test", state=state,
                        address="order@mask.test" if state == "active" else None)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


def main():
    source = Path(__file__).resolve().parents[1]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
    server.requests = []
    server.alias_state = "absent"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        run(source, server)
    finally:
        server.shutdown()
        server.server_close()


def run(source, server):
    with tempfile.TemporaryDirectory() as work:
        staging = Path(work) / "extension"
        staging.mkdir()
        for candidate in source.iterdir():
            if candidate.suffix in {".js", ".css", ".png", ".html", ".json"}:
                (staging / candidate.name).write_bytes(candidate.read_bytes())
        api_origin = f"http://localhost:{server.server_port}"
        config = (staging / "config.js").read_text(encoding="utf-8").replace("http://localhost:8080", api_origin)
        (staging / "config.js").write_text(config, encoding="utf-8")
        manifest = (staging / "manifest.json").read_text(encoding="utf-8").replace("http://localhost:8080", api_origin)
        (staging / "manifest.json").write_text(manifest, encoding="utf-8")
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=str(Path(work) / "profile"), channel="chromium",
                executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None, headless=True,
                args=[f"--disable-extensions-except={staging}", f"--load-extension={staging}"],
            )
            try:
                exercise(ctx, server)
            finally:
                ctx.close()


def exercise(ctx, server):
    page = ctx.pages[0]
    page.set_default_timeout(10000)
    signup = '<form><input type="email" name="email"></form>'
    signin = '<form id="login"><input type="text" name="login" autocomplete="username"><input type="password" autocomplete="current-password"></form>'
    def fixture(route):
        path = route.request.url.split(".test/")[-1]
        html = {
            "register": signup, "login": signin,
            "prefilled": signin.replace('name="login"', 'name="login" value="existing@personal.test"'),
            "dynamic": '<main></main>',
            "newsletter": '<form id="newsletter"><input type="email" name="email"></form>',
            "locked": signin,
            "cross-form": signin.replace('id="login"', 'id="login" action="https://else.example.test/"'),
        }.get(path, "<p>Other site</p>")
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
    ctx.route("https://*.example.test/**", fixture)
    page.goto("https://store.example.test/register")
    button = page.get_by_role("button", name="Подключить Укрытие", exact=True)
    expect(button).to_be_visible()
    # Synthetic DOM events from the site do not initiate an extension operation.
    button.evaluate("button => button.click()")
    assert server.requests == []
    with ctx.expect_page() as approval:
        button.click()
    approval.value.wait_for_url("**/?extension=connect#code=ABCDEF-BCDEFG")
    approval.value.close()
    page.bring_to_front()
    # Returning to the original form completes a pending exchange without a reload.
    create = page.get_by_role("button", name="Создать адрес", exact=True)
    expect(create).to_be_visible()
    create.click()
    expect(page.locator('input[type=email]')).to_have_value("order@mask.test")
    assert len([r for r in server.requests if r[0] == "/site/create"]) == 1
    page.goto("https://store.example.test/login")
    expect(page.locator("input[name=login]")).to_have_value("order@mask.test")
    expect(page.locator('input[type=password]')).to_have_value("")
    page.goto("https://store.example.test/prefilled")
    expect(page.get_by_role("button", name="Подставить адрес")).to_be_visible()
    expect(page.locator("input[name=login]")).to_have_value("existing@personal.test")
    page.goto("https://store.example.test/dynamic")
    page.locator("main").evaluate("(el, form) => el.innerHTML=form", signin)
    expect(page.locator("input[name=login]")).to_have_value("order@mask.test")
    page.locator("input[name=login]").fill("")
    page.locator('input[type=password]').focus()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(200)
    expect(page.locator("input[name=login]")).to_have_value("")
    for url in ["https://another.example.test/login", "https://store.example.test/cross-form", "https://store.example.test/newsletter"]:
        before = len(server.requests)
        page.goto(url)
        page.wait_for_timeout(250)
        expect(page.locator("input").first).to_have_value("")
        assert before == len(server.requests)
    server.alias_state = "disabled"
    page.goto("https://store.example.test/locked")
    expect(page.get_by_role("button", name="Адрес отключён")).to_be_disabled()
    expect(page.locator("input[name=login]")).to_have_value("")
    TestCase().assertEqual(1, sum(route == "/site/create" for route, _ in server.requests))
    print("PASS Chromium MV3 form creation, exact-origin autofill, dynamic forms, protected values, disabled state")


if __name__ == "__main__":
    main()
