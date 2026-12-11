"""Verify three-field signup filling through the installed extension in a temporary Chromium profile."""
import os
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright


SITE = "https://signup.example.test"
ALIAS = "generated@alias.example.test"
PASSWORD = "TestOnly!RandomPassword9"
FORM = """<form method="post" id="signup" action="/create-account">
  <label>Email <input id="email" type="email" required></label>
  <label>Пароль <input id="password" type="password" autocomplete="new-password" minlength="12" maxlength="60" required></label>
  <label>Повторите пароль <input id="repeat" type="password" autocomplete="new-password" minlength="16" maxlength="40" required></label>
  <button>Зарегистрироваться</button>
</form>"""


def check(context):
    worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
    page = context.pages[0]
    markup = FORM
    context.route(SITE + "/**", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=markup))
    page.goto(SITE + "/register")
    page.bring_to_front()
    tab = worker.evaluate("async () => (await chrome.tabs.query({active:true,lastFocusedWindow:true}))[0].id")

    def navigate(html=FORM, route="/register"):
        nonlocal markup
        markup = html
        page.goto(SITE + route)
        worker.evaluate("""async ({tab,origin}) => {
          const reply = await chrome.tabs.sendMessage(tab,{action:'login-document',origin},{frameId:0});
          globalThis.testTarget = {origin,documentKey:reply.documentKey};
        }""", {"tab": tab, "origin": SITE})

    def probe():
        return worker.evaluate("""tab => chrome.tabs.sendMessage(tab,{
          action:'registration-probe', ...globalThis.testTarget
        },{frameId:0})""", tab)

    def prepare(address=None, password=PASSWORD):
        return worker.evaluate("""async ({tab,address,password}) => {
          globalThis.signupPort?.disconnect();
          const port = chrome.tabs.connect(tab,{name:'ukrytie-registration-v1',frameId:0});
          globalThis.signupPort = port;
          globalThis.askForm = data => new Promise((resolve,reject) => {
            const timeout = setTimeout(() => reject(Error('Registration form timed out')),3000);
            const receive = result => {clearTimeout(timeout);port.onMessage.removeListener(receive);resolve(result);};
            port.onMessage.addListener(receive);
            port.postMessage({...globalThis.testTarget,...data});
          });
          return await globalThis.askForm({action:'prepare',password,address});
        }""", {"tab": tab, "address": address, "password": password})

    def fill(address=ALIAS, password=PASSWORD):
        return worker.evaluate("data => globalThis.askForm(data)", {"action": "fill", "address": address, "password": password})

    def fields():
        return page.locator("form input").evaluate_all("els => els.map(el=>el.value)")

    navigate()
    page.evaluate("""() => {window.submits = 0;document.addEventListener('submit',e=>{e.preventDefault();window.submits++});}""")
    assert probe() == {"available": True, "minLength": 16, "maxLength": 40, "occupied": False}
    assert prepare() == {"state": "ready"} and fields() == ["", "", ""]
    assert fill() == {"state": "filled"} and fields() == [ALIAS, PASSWORD, PASSWORD]
    assert page.evaluate("window.submits") == 0 and not probe()["occupied"]
    assert prepare(ALIAS) == {"state": "ready"} and fill() == {"state": "filled"}
    print("PASS one alias and one password in both fields, native validation, no automatic submit", flush=True)

    navigate(FORM.replace(' autocomplete="new-password"', ""))
    assert prepare(ALIAS)["state"] == "ready"
    assert fill()["state"] == "filled"
    navigate()
    page.locator("#email").fill(ALIAS)
    assert probe()["occupied"] and prepare()["reason"] == "occupied"
    assert prepare(ALIAS)["state"] == "ready" and fill()["state"] == "filled"
    navigate()
    assert worker.evaluate("""({tab,origin,address}) => chrome.tabs.sendMessage(tab,
      {action:'manual-fill',origin,address},{frameId:0})""", {"tab": tab, "origin": SITE, "address": ALIAS}) == {"filled": True}
    assert not probe()["occupied"] and prepare(ALIAS)["state"] == "ready" and fill()["state"] == "filled"
    navigate()
    page.locator("#repeat").fill("previously-typed")
    assert probe()["occupied"] and prepare()["reason"] == "occupied"
    assert fields() == ["", "", "previously-typed"]
    navigate(FORM.replace('id="repeat"', 'id="repeat" pattern="[A-Z]{16,40}"'))
    assert prepare()["reason"] == "policy"
    assert fields() == ["", "", ""]
    navigate()
    assert prepare(password="short")["reason"] == "policy"
    assert prepare(password="A" * 41)["reason"] == "policy"
    for html in [
        FORM.replace('method="post"', 'method="get"'), FORM + FORM,
        FORM.replace('action="/create-account"', 'action="https://other.example.test/join"'),
        FORM.replace('id="repeat"', 'id="repeat" disabled'), FORM.replace('id="email"', 'id="email" readonly'),
        FORM.replace('autocomplete="new-password"', 'autocomplete="current-password"', 1),
        FORM + '<button form="signup" formtarget="_blank">другая вкладка</button>',
        FORM + '<input form="signup" type="image" formmethod="get">',
        FORM + '<button form="signup" formaction="https://other.example.test">другой сайт</button>',
        FORM.replace('action="/create-account"', 'action="/reset-password"'),
        FORM.replace("<button>", "<input type=password hidden><button>"),
        FORM.replace("<button>", "<input type=email name=another><button>"),
    ]:
        navigate(html)
        assert probe() == {"available": False}
        assert prepare()["state"] == "unavailable"
    print("PASS protected existing values, both fields' password rules and unsupported forms", flush=True)

    for mutation in [
        "document.querySelector('#repeat').replaceWith(document.querySelector('#repeat').cloneNode())",
        "history.pushState({}, '', '/other')",
        "document.querySelector('form').action='https://other.example.test'",
        "document.querySelector('#repeat').maxLength=17",
        "document.querySelector('#email').addEventListener('input',()=>document.querySelector('#repeat').readOnly=true)",
        "document.querySelector('#email').addEventListener('input',()=>document.querySelector('#repeat').pattern='[A-Z]+')",
        "document.querySelector('#password').addEventListener('input',()=>document.querySelector('form').action='/login')",
        "document.querySelector('#password').addEventListener('change',()=>document.querySelector('#repeat').replaceWith(document.querySelector('#repeat').cloneNode()))",
    ]:
        navigate()
        assert prepare()["state"] == "ready"
        page.evaluate(mutation)
        assert fill()["state"] == "unavailable"
        assert fields() == ["", "", ""]
    navigate()
    assert prepare(ALIAS)["state"] == "ready"
    assert fill(address="different@alias.example.test")["state"] == "unavailable"
    navigate()
    assert prepare()["state"] == "ready"
    page.locator("#password").fill("own-input")
    assert fill()["state"] == "unavailable" and fields() == ["", "own-input", ""]
    print("PASS bound document and controls, revalidation after page events, preserved edits", flush=True)


def main():
    extension = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(Path(work) / "profile"), channel="chromium", headless=True,
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None,
            args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
        )
        try:
            check(context)
        finally:
            context.close()


if __name__ == "__main__":
    main()
