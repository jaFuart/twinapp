"""Verify that the popup fetches registration mail only after the user asks."""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


POPUP = Path(__file__).resolve().parents[1].joinpath("popup.html").as_uri()
FIXTURE = """
window.fixture = {calls:[], ...INITIAL};
const origin = 'https://store.example.test:8443';
const address = 'this-alias-belongs-to-the-registration-card@alias.example.test';
Object.defineProperty(chrome, 'runtime', {value:{async sendMessage(m) {
  const f = window.fixture;
  f.calls.push(m.action);
  if(m.action === 'status') return {ok:true,state:'linked',origin,tabId:12,documentKey:'confirm'};
  if(m.origin !== origin || m.documentKey !== 'confirm' || m.tabId !== 12)
    throw Error('Wrong page target');
  if(m.action === 'popup-save-state') return {ok:true,offer:false};
  if(m.action === 'registration-code-state') return {ok:true,state:f.initial,address};
  if(m.action === 'registration-code-unlock') {
    if(m.password !== 'account-test' || m.code !== '123456') return {ok:false,message:'Проверьте пароль и MFA.'};
    return {ok:true,state:'ready',address};
  }
  if(m.action === 'registration-code-fill') {
    if(Object.keys(m).sort().join(',') !== 'action,documentKey,origin,tabId')
      throw Error('Unexpected request fields');
    return {ok:true,state:f.responses.shift(),code:'842791'};
  }
  if(m.action === 'login-lock') return {ok:true,state:'locked'};
  throw Error('Unexpected action');
}}});
"""


def scenario(browser, initial, responses, query=""):
    page = browser.new_page(viewport={"width": 320, "height": 580}, locale="ru-RU")
    page.add_init_script(FIXTURE.replace("INITIAL", json.dumps({"initial": initial, "responses": responses})))
    page.goto(POPUP + query)
    return page


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        p = scenario(browser, "locked", ["waiting", "filled"])
        expect(p.get_by_role("heading", name="Подтверждение почты")).to_be_visible()
        expect(p.locator("#site-title")).to_have_text("store.example.test:8443")
        expect(p.locator("#mail-code-address")).to_contain_text("@alias.example.test")
        expect(p.locator("#email-panel")).to_be_hidden()
        expect(p.locator("#mail-code-fill")).to_be_hidden()
        assert p.evaluate("fixture.calls") == ["status", "popup-save-state", "registration-code-state"]
        p.locator("#mail-code-password").fill("wrong")
        p.locator("#mail-code-mfa").fill("000000")
        p.locator("#mail-code-unlock").click()
        expect(p.locator("#mail-code-feedback")).to_contain_text("Проверьте пароль")
        expect(p.locator("#mail-code-password")).to_have_value("")
        expect(p.locator("#mail-code-mfa")).to_have_value("")
        p.locator("#mail-code-password").fill("account-test")
        p.locator("#mail-code-mfa").fill("123456")
        p.locator("#mail-code-mfa").press("Enter")
        fill = p.locator("#mail-code-fill")
        expect(fill).to_have_text("Подставить код из письма")
        expect(fill).to_be_focused()
        assert "registration-code-fill" not in p.evaluate("fixture.calls")
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        fill.press("Enter")
        expect(p.locator("#mail-code-feedback")).to_contain_text("письмо пока не найдено")
        expect(fill).to_have_text("Проверить ещё раз")
        assert p.evaluate("fixture.calls.filter(x=>x==='registration-code-fill').length") == 1
        fill.click()
        expect(p.locator("#mail-code-feedback")).to_contain_text("Код подставлен")
        expect(fill).to_be_hidden()
        assert p.evaluate("fixture.calls.filter(x=>x==='registration-code-fill').length") == 2
        assert p.evaluate("""() => ![document.body.textContent, ...[...document.querySelectorAll('input')]
            .map(el => el.value)].join(' ').includes('842791')""")
        p.locator("#mail-code-lock").click()
        expect(p.locator("#mail-code-auth")).to_be_visible()
        p.close()

        p = scenario(browser, "ready", ["unavailable", "expired"])
        fill = p.locator("#mail-code-fill")
        fill.click()
        expect(p.locator("#mail-code-feedback")).to_contain_text("поле кода пустое")
        fill.click()
        expect(p.locator("#mail-code-feedback")).to_contain_text("Время подстановки истекло")
        expect(fill).to_be_hidden()
        p.close()
        p = scenario(browser, "expired", [])
        expect(p.locator("#mail-code-feedback")).to_contain_text("Время подстановки истекло")
        expect(p.locator("#mail-code-fill")).to_be_hidden()
        assert "registration-code-fill" not in p.evaluate("fixture.calls")
        p.close()
        p = scenario(browser, "ready", [], "?tabId=12")
        expect(p.locator("#save-result")).to_be_visible()
        expect(p.locator("#mail-code-panel")).to_be_hidden()
        assert "registration-code-state" not in p.evaluate("fixture.calls")
        browser.close()
        print("PASS registration code popup, explicit fill, delayed mail, unlock, expiry, 320px and save fallback")


if __name__ == "__main__":
    run()
