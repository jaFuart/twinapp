"""Verify the MV3 save offer lifecycle in a disposable browser with synthetic pages and API."""
import os
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from save_forms import CONSENT, FORM, LOGIN, OFFER, PASSWORD, click_ax


ORIGIN = "https://store.example.test"
LANDING = "<h1>Добро пожаловать</h1><p>Учебный кабинет</p>"


def wait_for_empty(page, worker):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if worker.evaluate("async () => !Object.keys(await chrome.storage.session.get(null)).some(k => k.startsWith('save-offer:'))"):
            return
        page.wait_for_timeout(60)
    raise AssertionError("The temporary offer was retained")


def exercise(ctx):
    page = ctx.pages[0]
    worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    # Simulate the missing openPopup API of older Chromium while keeping real tabs, permissions,
    # alarms, sender identities, content scripts and MV3 storage. No external API receives data.
    worker.evaluate("""async() => {
        await chrome.storage.local.set({linkedAccount:{id:'local-qa',token:'test-token'}});
        chrome.action.openPopup = async () => { throw Error('unavailable on this test build'); };
        globalThis.apiCalls = [];
        globalThis.fetch = async (url, init) => {
            const path = new URL(url).pathname;
            const body = JSON.parse(init.body);
            apiCalls.push({path, keys:Object.keys(body)});
            if (path.endsWith('/credentials/unlock') && body.password==='test-account-password')
                return Response.json({grant:'sample-grant', expires_at:Math.floor(Date.now()/1000)+300});
            if (path.endsWith('/credentials/save-options')) return Response.json({items:[],can_create:true});
            throw Error('Unexpected API request in save lifecycle test');
        };
    }""")
    def fixture(route):
        body = FORM if urlsplit(route.request.url).path == "/login" else LANDING
        route.fulfill(content_type="text/html; charset=utf-8", body=body)
    ctx.route("https://*.example.test/**", fixture)

    def offer():
        page.bring_to_front()
        page.goto(ORIGIN + "/login")
        expect(page.locator(CONSENT)).to_be_visible()
        page.locator(CONSENT).click()
        page.locator("#user").fill(LOGIN)
        page.locator("#pw").fill(PASSWORD)
        page.get_by_role("button", name="Войти", exact=True).click()
        expect(page.locator(OFFER)).to_be_visible()
        assert worker.evaluate("""async pw => {
            const local = await chrome.storage.local.get(null);
            const rows = Object.entries(await chrome.storage.session.get(null)).filter(([k])=>k.startsWith('save-offer:'));
            return rows.length===1 && rows[0][1].password===pw && !JSON.stringify(local).includes(pw);
        }""", PASSWORD)

    def open_editor():
        with ctx.expect_page() as opened:
            click_ax(page, "Открыть расширение")
        editor = opened.value
        editor.wait_for_url("chrome-extension://*/popup.html?tabId=*")
        expect(editor.locator("#save-origin")).to_have_text(ORIGIN)
        return editor, int(parse_qs(urlsplit(editor.url).query)["tabId"][0])

    offer()
    editor, source_tab = open_editor()
    expect(editor.locator("#save-unlock-password")).to_be_visible()
    # Opening the same extension URL in a second tab must not make it the trusted offer editor.
    copy = ctx.new_page()
    copy.goto(editor.url)
    expect(copy.locator("#save-outcome")).to_contain_text("больше не действует")
    expect(copy.locator("#save-unlock-password")).to_be_hidden()
    copy.close()
    editor.bring_to_front()
    editor.locator("#save-unlock-password").fill("test-account-password")
    editor.locator("#save-unlock").click()
    editor.locator("#save-options").click()
    expect(editor.locator("#save-commit")).to_be_visible()
    assert PASSWORD not in editor.locator("body").inner_text()
    assert all("password" not in msg["keys"] for msg in worker.evaluate("apiCalls") if msg["path"].endswith("save-options"))
    editor.locator("#save-dismiss").click()
    expect(editor.locator("#save-outcome")).to_have_text("Сохранение отменено.")
    wait_for_empty(editor, worker)
    assert not worker.evaluate("async id => Boolean(await chrome.action.getBadgeText({tabId:id}))", source_tab)
    editor.close()
    print("PASS bound fallback editor, metadata-only options, cancellation, session erasure and badge cleanup", flush=True)

    offer()
    editor, source_tab = open_editor()
    editor.locator("#save-options").click()
    expect(editor.locator("#save-commit")).to_be_visible()
    page.goto("https://different.example.test/account")
    wait_for_empty(editor, worker)
    editor.locator("#save-commit").click()
    expect(editor.locator("#save-outcome")).to_contain_text("истекло")
    assert not any(m["path"].endswith("/credentials/save") for m in worker.evaluate("apiCalls"))
    editor.close()
    print("PASS cross-origin navigation erased the offer and stale confirmation caused no write", flush=True)

    offer()
    worker.evaluate("""async () => {
        const key=Object.keys(await chrome.storage.session.get(null)).find(k=>k.startsWith('save-offer:'));
        const row=(await chrome.storage.session.get(key))[key];
        const expiresAt=Date.now()+150;
        await chrome.storage.session.set({[key]:{...row,expiresAt}});
        await chrome.alarms.create(key,{when:expiresAt});
    }""")
    wait_for_empty(page, worker)
    expect(page.locator(OFFER)).to_have_count(0)
    print("PASS a real browser alarm removed the retained test secret and the page offer", flush=True)


def main():
    source = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(Path(work) / "profile"), channel="chromium", headless=True,
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None,
            args=[f"--disable-extensions-except={source}", f"--load-extension={source}"],
        )
        try:
            exercise(ctx)
        finally:
            ctx.close()


if __name__ == "__main__":
    main()
