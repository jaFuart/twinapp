"""Verify the document-bound worker/content port on local Chromium fixtures."""
import os
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ORIGIN = "https://shop.example.test"
ALIAS = "local-mask@alias.test"
LOGIN = "fixture-user"
PASSWORD = "fixture-password-only"
FORM = ('<form id="login" method="post" action="/session">'
        '<label>Email или логин <input id="user" name="user_login" autocomplete="username"></label>'
        '<label>Пароль <input id="pw" type="password" autocomplete="current-password"></label>'
        '<button>Войти</button></form>')


def exercise(ctx):
    page = ctx.pages[0]
    html = FORM
    ctx.route(ORIGIN + "/**", lambda route: route.fulfill(
        body=html, content_type="text/html; charset=utf-8"))
    worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    page.goto(ORIGIN + "/login")
    page.bring_to_front()
    tab_id = worker.evaluate("async () => (await chrome.tabs.query({active:true, lastFocusedWindow:true}))[0].id")

    def navigate(markup):
        nonlocal html
        html = markup
        page.goto(ORIGIN + "/login")
        # A document-idle content script also installs the older address affordance.
        page.wait_for_load_state("load")

    def prepare(key=None):
        return worker.evaluate("""async ({tab,origin,key}) => {
            const options = {frameId:0};
            const probe = await chrome.tabs.sendMessage(tab, {action:'login-document',origin}, options);
            globalThis.credentialKey = key || probe.documentKey;
            globalThis.credentialPort?.disconnect();
            globalThis.credentialPort = chrome.tabs.connect(tab,{name:'ukrytie-login-fill-v1',...options});
            globalThis.exchangeOnPort = msg => new Promise((resolve,reject) => {
                const port = globalThis.credentialPort;
                const timer = setTimeout(() => {port.onMessage.removeListener(reply);reject(Error('Port timed out'));}, 3000);
                function reply(result) {clearTimeout(timer);port.onMessage.removeListener(reply);resolve(result);}
                port.onMessage.addListener(reply);
                port.postMessage({...msg,origin,documentKey:globalThis.credentialKey});
            });
            return await globalThis.exchangeOnPort({action:'prepare'});
        }""", {"tab": tab_id, "origin": ORIGIN, "key": key})

    def fill(login=LOGIN):
        return worker.evaluate("data => globalThis.exchangeOnPort(data)",
                               {"action": "fill", "login": login, "address": ALIAS, "password": PASSWORD})

    def blank_password():
        expect(page.locator("#pw")).to_have_value("")

    def ready():
        assert prepare() == {"state": "ready"}

    def denied(result):
        assert result["state"] == "unavailable" and set(result) == {"state", "message"}
        assert PASSWORD not in result["message"] and ALIAS not in result["message"]

    navigate(FORM)
    page.evaluate("""() => {window.submits = 0;document.addEventListener('submit',e => {e.preventDefault();window.submits++;});}""")
    ready()
    assert fill() == {"state": "filled"}
    expect(page.locator("#user")).to_have_value(LOGIN)
    expect(page.locator("#pw")).to_have_value(PASSWORD)
    assert page.evaluate("window.submits") == 0
    denied(fill())

    navigate(FORM)
    worker.evaluate("""async ([tab,origin,address]) => {
        const result = await chrome.tabs.sendMessage(tab,{action:'manual-fill',origin,address},{frameId:0});
        if (!result.filled) throw Error('Fixture alias was not placed');
    }""", [tab_id, ORIGIN, ALIAS])
    ready()
    assert fill() == {"state": "filled"}
    expect(page.locator("#user")).to_have_value(LOGIN)
    for login, expected in [(LOGIN, ALIAS), ("account@shop.test", "account@shop.test")]:
        navigate(FORM.replace('id="user"', 'id="user" type="email"'))
        ready()
        assert fill(login) == {"state": "filled"}
        expect(page.locator("#user")).to_have_value(expected)

    navigate(FORM)
    page.locator("#user").fill("previous-user")
    ready()
    denied(fill())
    expect(page.locator("#user")).to_have_value("previous-user")
    blank_password()
    page.locator("#user").fill(LOGIN)
    ready()
    assert fill() == {"state": "filled"}
    page.locator("#pw").fill("already-entered")
    denied(prepare())
    expect(page.locator("#pw")).to_have_value("already-entered")

    for markup in [
        FORM.replace('method="post"', 'method="get"'),
        FORM.replace('action="/session"', 'action="https://else.example.test/"'),
        FORM + '<button form="login" formaction="https://else.example.test/">Submit</button>',
        FORM + '<input form="login" type="image" formmethod="get">',
        FORM.replace('current-password', 'new-password'),
        FORM.replace('action="/session"', 'action="/reset-password"'),
        FORM.replace('id="pw"', 'id="pw" hidden'),
        FORM.replace('id="user"', 'id="user" readonly'),
        FORM.replace('<button>', '<input type="password" hidden><button>'),
        FORM + FORM.replace('id="login"', 'id="other"'),
        '<iframe srcdoc="<form method=post><input autocomplete=username><input type=password></form>"></iframe>',
    ]:
        navigate(markup)
        denied(prepare())

    for mutation in [
        "document.querySelector('#pw').replaceWith(document.querySelector('#pw').cloneNode())",
        "history.pushState({}, '', '/after-login')",
        "document.querySelector('form').action='https://else.example.test/'",
        "document.querySelector('#pw').readOnly=true",
        "document.querySelector('#user').addEventListener('input', () => document.querySelector('#pw').replaceWith(document.querySelector('#pw').cloneNode()))",
    ]:
        navigate(FORM)
        ready()
        page.evaluate(mutation)
        denied(fill())
        blank_password()

    navigate(FORM)
    ready()
    page.locator("#user").fill("edited-mid-request")
    denied(fill())
    blank_password()
    navigate(FORM)
    denied(prepare("different-document"))
    blank_password()
    print("PASS bound login fields, visible POST forms, selected identifier, protected existing values and changed documents")


def main():
    source = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(Path(work) / "profile"), channel="chromium",
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None, headless=True,
            args=[f"--disable-extensions-except={source}", f"--load-extension={source}"],
        )
        try:
            exercise(ctx)
        finally:
            ctx.close()


if __name__ == "__main__":
    main()
