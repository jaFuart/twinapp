"""Verify opt-in save and post-sign-in offers using an isolated Chromium profile and local fixtures."""
import json
import os
import shutil
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from credential_forms import FORM, LOGIN, ORIGIN, PASSWORD


CONSENT = '[data-ukrytie-save="consent"]'
OFFER = '[data-ukrytie-save="offer"]'
WORKER = """
let linked = true, pending = null, expiry = 120000;
const attempts = [];
chrome.runtime.onMessage.addListener((message,sender,reply) => {
  if (message.action) return reply({ok:true,state:'unseen'});
  const {documentId,origin} = sender;
  switch (message.type) {
    case 'save-enabled':
      if (pending && pending.documentId !== documentId) pending = null;
      return reply({enabled:linked});
    case 'save-attempt':
      attempts.push({keys:Object.keys(message).sort(), exact:message.login===LOGIN && message.password===PASSWORD});
      pending = {documentId,origin};
      return reply({ok:true});
    case 'save-challenge':
      if (pending?.origin===origin) pending.documentId = documentId;
      return reply({ok:true});
    case 'save-arrival':
      return reply({offer:linked && pending?.origin===origin && (pending.documentId===documentId)===message.sameDocument,
                    expiresAt:Date.now()+expiry,offerId:'sample'});
    case 'save-dismiss':
      pending = null;
      return reply({ok:true});
    case 'save-open':
      return reply({opened:true});
  }
});
"""


def click_ax(page, name):
    """Activate a genuine button in a closed shadow root through Chromium's AX tree."""
    cdp = page.context.new_cdp_session(page)
    try:
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        node = next(n for n in nodes if n.get("role", {}).get("value") == "button" and
                    n.get("name", {}).get("value") == name)
        quad = cdp.send("DOM.getBoxModel", {"backendNodeId": node["backendDOMNodeId"]})["model"]["content"]
        page.mouse.click(sum(quad[::2]) / 4, sum(quad[1::2]) / 4)
    finally:
        cdp.detach()


def exercise(ctx):
    window = ctx.pages[0]
    worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    markup = FORM
    result = "<h1>Добро пожаловать</h1>"
    ctx.route(ORIGIN + "/**", lambda route: route.fulfill(content_type="text/html; charset=utf-8",
              body=result if route.request.method == "POST" else markup))

    def navigate(html=FORM, ready=True):
        nonlocal markup
        markup = html
        window.goto(ORIGIN + "/login")
        if ready:
            expect(window.locator(CONSENT)).to_be_visible()
        else:
            window.wait_for_timeout(250)
            expect(window.locator(CONSENT)).to_have_count(0)

    def inputs():
        window.locator("#user").fill(LOGIN)
        window.locator("#pw").fill(PASSWORD)

    def submit():
        window.get_by_role("button", name="Войти", exact=True).click()

    def attempts():
        return worker.evaluate("attempts")

    def arm():
        window.locator(CONSENT).click()

    def no_offer():
        window.wait_for_timeout(750)
        expect(window.locator(OFFER)).to_have_count(0)

    # Default collection is strictly metadata-only, even for an actual user submission.
    navigate()
    inputs()
    assert not attempts()
    submit()
    expect(window.locator(OFFER)).to_be_visible()
    assert attempts() == [{"keys": ["type"], "exact": False}]
    click_ax(window, "Позже")
    expect(window.locator(OFFER)).to_have_count(0)

    # Opt-in and Enter submit; programmatic events and later retries do not reuse the choice.
    navigate()
    inputs()
    arm()
    assert len(attempts()) == 1
    window.locator("#pw").press("Enter")
    expect(window.locator(OFFER)).to_be_visible()
    assert attempts()[-1] == {"keys": ["login", "password", "type"], "exact": True}
    click_ax(window, "Открыть расширение")
    expect(window.locator(OFFER)).to_have_count(0)

    navigate()
    inputs()
    arm()
    arm()
    submit()
    expect(window.locator(OFFER)).to_be_visible()
    assert attempts()[-1]["keys"] == ["type"]
    click_ax(window, "Позже")

    navigate()
    inputs()
    arm()
    count = len(attempts())
    window.evaluate("""() => {
        const form = document.querySelector('form');
        form.addEventListener('submit',e=>e.preventDefault());
        form.dispatchEvent(new Event('submit',{bubbles:true}));
        form.requestSubmit();
    }""")
    no_offer()
    assert len(attempts()) == count
    window.evaluate("document.querySelector('#pw').replaceWith(document.querySelector('#pw').cloneNode())")
    window.wait_for_timeout(150)
    window.locator("#pw").fill(PASSWORD)
    submit()
    assert attempts()[-1]["keys"] == ["type"]
    no_offer()
    window.evaluate("document.body.innerHTML='<h1>Вход не удался</h1><p role=alert>Неверный пароль</p>'")
    no_offer()
    assert worker.evaluate("pending === null")

    navigate()
    inputs()
    arm()
    window.evaluate("""document.querySelector('form').addEventListener('submit', e => {
      e.preventDefault(); document.body.innerHTML='<h1>Личный кабинет</h1>';
    })""")
    submit()
    expect(window.locator(OFFER)).to_be_visible()
    assert attempts()[-1]["exact"]
    click_ax(window, "Позже")

    result = FORM + '<p role="alert">Неверный пароль</p>'
    navigate()
    inputs()
    arm()
    submit()
    no_offer()
    assert worker.evaluate("pending === null")
    result = '<h1>Подтвердите вход</h1><input autocomplete="one-time-code">'
    navigate()
    inputs()
    submit()
    no_offer()
    assert worker.evaluate("pending !== null")
    worker.evaluate("expiry=900")
    window.evaluate("document.body.innerHTML='<h1>Личный кабинет</h1>'")
    expect(window.locator(OFFER)).to_be_visible()
    expect(window.locator(OFFER)).to_have_count(0, timeout=4000)

    for html in [
        FORM.replace('method="post"', 'method="get"'),
        FORM.replace('action="/session"', 'action="https://else.example.test/"'),
        FORM.replace('action="/session"', 'action="/reset-password"'),
        FORM.replace('current-password', 'new-password'),
        FORM + '<input form="login" type="image" formtarget="_blank">',
        FORM.replace("method=", 'target="_blank" method='),
        FORM + '<input autocomplete="one-time-code">',
        FORM + FORM.replace('id="login"', 'id="other"'),
        '<iframe srcdoc="<form method=post><input autocomplete=username><input type=password></form>"></iframe>',
    ]:
        navigate(html, ready=False)

    worker.evaluate("linked=false")
    count = len(attempts())
    navigate(ready=False)
    inputs()
    submit()
    no_offer()
    assert len(attempts()) == count
    print("PASS opt-in, metadata-only default, full-page and SPA arrivals, dismiss, failed/MFA sign-ins, unsafe or replaced forms")


def main():
    source = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        package = Path(work) / "extension"
        package.mkdir()
        for name in ("config.js", "forms.js", "save-form.js"):
            shutil.copyfile(source / name, package / name)
        (package / "manifest.json").write_text(json.dumps({
            "manifest_version": 3, "name": "Save form fixture", "version": "1.0",
            "background": {"service_worker": "worker.js"},
            "content_scripts": [{"matches": [ORIGIN + "/*"], "js": ["config.js", "forms.js", "save-form.js"]}],
        }), encoding="utf-8")
        (package / "worker.js").write_text(f"const LOGIN={json.dumps(LOGIN)},PASSWORD={json.dumps(PASSWORD)};\n" + WORKER,
                                          encoding="utf-8")
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(Path(work) / "profile"), channel="chromium", headless=True,
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None,
            args=[f"--disable-extensions-except={package}", f"--load-extension={package}"],
        )
        try:
            exercise(ctx)
        finally:
            ctx.close()


if __name__ == "__main__":
    main()
