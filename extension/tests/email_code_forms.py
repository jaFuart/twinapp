"""Use a temporary Chromium profile and synthetic email-confirmation forms."""
import os
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright


SITE = "https://signup.example.test"
CODE = "017254"
ONE = """<main><h1>Письмо отправлено</h1><p>Проверьте письмо во входящих.</p>
<form id="confirm" action="/confirm" method="post">
<label for="code">Код из письма</label><input id="code" name="code" autocomplete="one-time-code"
inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required><button>Подтвердить регистрацию</button></form></main>"""
DIGITS = "".join(f'<input aria-label="Digit {i}" maxlength="1" inputmode="numeric" required>' for i in range(1, 7))
SPLIT = f'<h1>Verify your email address</h1><form action="/verify-email" method="post">{DIGITS}<button>Confirm</button></form>'


def check(context):
    worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
    page = context.pages[0]
    markup = ONE
    context.route(SITE + "/**", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=markup))
    page.goto(SITE + "/register")
    page.bring_to_front()
    tab = worker.evaluate("async () => (await chrome.tabs.query({active:true,lastFocusedWindow:true}))[0].id")

    def navigate(html=ONE, path="/register"):
        nonlocal markup
        markup = html
        page.goto(SITE + path)
        worker.evaluate("""async ({tab,origin}) => {
          const reply = await chrome.tabs.sendMessage(tab,{action:'login-document',origin},{frameId:0});
          globalThis.codeTarget = {origin,documentKey:reply.documentKey};
        }""", {"tab": tab, "origin": SITE})

    def probe():
        return worker.evaluate("""tab => chrome.tabs.sendMessage(tab,
          {action:'registration-code-probe',...codeTarget},{frameId:0})""", tab)["available"]

    def prepare():
        return worker.evaluate("""async tab => {
          globalThis.codePort?.disconnect();
          const port = chrome.tabs.connect(tab,{name:'ukrytie-registration-code-v1',frameId:0});
          globalThis.codePort = port;
          globalThis.askCode = data => new Promise((resolve,reject) => {
            const timeout = setTimeout(()=>reject(Error("The form did not reply")),3000);
            const receive = reply => {clearTimeout(timeout);port.onMessage.removeListener(receive);resolve(reply);};
            port.onMessage.addListener(receive);port.postMessage({...codeTarget,...data});
          });
          return await askCode({action:'prepare'});
        }""", tab)

    def fill(code=CODE):
        return worker.evaluate("code => askCode({action:'fill',code})", code)

    def values():
        return page.locator("form input").evaluate_all("els => els.map(el=>el.value)")

    navigate()
    page.evaluate("""() => {
      window.events = [];
      for (const kind of ['input','change','submit']) {
        document.addEventListener(kind,e=>{if(kind==='submit') e.preventDefault();events.push(kind)});
      }
    }""")
    assert probe() and prepare() == {"state": "ready"} and values() == [""]
    assert fill() == {"state": "filled"} and values() == [CODE]
    assert page.evaluate("window.events") == ["input", "change"] and page.url == SITE + "/register"
    assert fill()["state"] == "unavailable"
    navigate(ONE.replace("Письмо отправлено", "Проверьте код"), "/confirm")
    assert prepare()["state"] == "ready" and fill()["state"] == "filled"
    navigate(SPLIT)
    assert probe() and prepare()["state"] == "ready" and fill()["state"] == "filled" and values() == list(CODE)
    navigate('<div id="root"><section><h1>Verify your email address</h1>' +
             SPLIT.split("</h1>")[1].replace("/verify-email", "/confirm") + '</section></div>')
    assert probe() and prepare()["state"] == "ready" and fill()["state"] == "filled"
    print("PASS single and segmented email-confirmation forms, leading zero, input events and manual submit", flush=True)

    for markup_bad, path in [
        (ONE.replace('method="post"', 'method="get"'), "/register"),
        (ONE.replace('action="/confirm"', 'action="https://elsewhere.example.test/confirm"'), "/register"),
        (ONE + '<button form="confirm" formaction="https://other.example.test/send">send</button>', "/register"),
        (ONE + '<input form="confirm" type="image" formmethod="get">', "/register"),
        (ONE + '<button form="confirm" formtarget="_blank">send</button>', "/register"),
        (ONE + ONE, "/register"), (ONE.replace('id="code" name', 'id="code" readonly name'), "/register"),
        (ONE.replace('id="code" name', 'id="code" style="visibility:hidden" name'), "/register"),
        (ONE.replace("<button>", "<input type=password><button>"), "/register"),
        (SPLIT.replace("Confirm", "Confirm payment"), "/register"),
        (SPLIT.replace("Verify your email address", "Change your email address"), "/verify"),
        (SPLIT.replace("Verify your email address", "Reset your password by email"), "/register"),
        (SPLIT.replace("Verify your email address", "Verify your phone number — SMS"), "/register"),
        (ONE.replace("Письмо отправлено", "Вход в аккаунт"), "/confirm"),
        (ONE, "/two-factor"), (ONE, "/password-recovery"), (ONE, "/login/verify"),
        (SPLIT.replace("Verify your email address", "Verification code").replace("verify-email", "verify"), "/verify"),
        (SPLIT.replace(DIGITS, DIGITS + '<input type="text" name="other">'), "/verify"),
    ]:
        navigate(markup_bad, path)
        assert not probe() and prepare()["state"] == "unavailable", path
    navigate(SPLIT)
    page.get_by_label("Digit 2").fill("9")
    assert prepare()["state"] == "unavailable" and values() == ["", "9", "", "", "", ""]
    print("PASS unrelated challenges, non-local targets, ambiguous and occupied fields are excluded", flush=True)

    for mutation in [
        "document.forms[0].action = '/changed'", "history.pushState({},'', '/next')",
        "document.querySelector('input').replaceWith(document.querySelector('input').cloneNode())",
        "document.querySelector('button').formMethod = 'get'", "document.querySelector('input').pattern = '[a-z]'",
        "document.querySelector('h1').textContent = 'Two-factor authentication'",
        "document.querySelector('input').addEventListener('input',()=>document.forms[0].action='/changed')",
        "document.querySelector('input').addEventListener('change',()=>document.querySelectorAll('input')[1].maxLength=2)",
    ]:
        navigate(SPLIT)
        assert prepare()["state"] == "ready"
        page.evaluate(mutation)
        assert fill()["state"] == "unavailable" and values() == [""] * 6
    navigate()
    assert prepare()["state"] == "ready"
    page.locator("#code").fill("8")
    assert fill()["state"] == "unavailable" and values() == ["8"]
    navigate(SPLIT)
    assert prepare()["state"] == "ready" and fill("1234")["state"] == "unavailable" and values() == [""] * 6
    navigate()
    assert prepare()["state"] == "ready" and fill("1a23")["state"] == "unavailable" and values() == [""]
    print("PASS changed document, form, controls, policy and manual edits cancel the fill", flush=True)


if __name__ == "__main__":
    extension = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(Path(work) / "profile"), channel="chromium", headless=True,
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None,
            args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
        )
        try:
            check(ctx)
        finally:
            ctx.close()
