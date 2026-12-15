"""Exercise the actual popup with synthetic worker replies and a temporary Chromium profile."""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


POPUP = Path(__file__).resolve().parents[1].joinpath("popup.html").as_uri()
FIXTURE = """
window.fixture = {calls:[], minLength:16, maxLength:64, ...INITIAL};
const origin = 'https://register.example.test:8443';
Object.defineProperty(chrome, 'runtime', {value:{async sendMessage(m) {
  const f = window.fixture;
  f.calls.push(m);
  if(m.action === 'status') return {ok:true,state:'linked',origin,tabId:12,documentKey:'page'};
  if(m.action === 'popup-save-state') return {ok:true,offer:false};
  if(m.action === 'registration-code-state') return {ok:true,state:'unavailable'};
  if(m.action === 'popup-lookup') return {ok:true,state:f.id?'active':'absent',address:f.address};
  if(m.action === 'popup-create'){
    f.id='card-from-email'; f.address='issued@alias.test'; f.state='empty'; return {ok:true,state:'active',address:f.address};
  }
  if(m.action === 'login-lock') { f.state='locked'; return {ok:true,state:'locked'}; }
  if(!m.action.startsWith('registration-') || m.documentKey !== 'page' || m.origin !== origin || m.tabId !== 12)
    throw Error('Unexpected popup request');
  if(m.action === 'registration-unlock'){
    if(m.password !== 'account-test' || m.code !== '123456' || m.vaultKey !== 'x'.repeat(43))
      throw Error('Unexpected proof');
    f.state='new';
  }
  if(m.action === 'registration-state' || m.action === 'registration-unlock')
    return {ok:true,state:f.state,id:f.id,address:f.address,minLength:f.minLength,maxLength:f.maxLength};
  if(m.action === 'registration-apply'){
    if(m.expectedId!==(f.id || null) || !m.password) throw Error('Unexpected registration');
    f.state='saved'; f.id=f.id || 'card-a';
    return {ok:true,state:f.outcome || 'filled',id:f.id,address:f.address || 'sample@alias.test',
      message:'Проверьте форму',mailCodeAvailable:f.mailCodeAvailable};
  }
  if(m.action === 'registration-reuse'){
    if(m.expectedId !== 'card-a' || 'password' in m) throw Error('Unexpected credential');
    return {ok:true,state:'filled',id:f.id,address:'sample@alias.test'};
  }
  throw Error('Unexpected action');
}}});
"""


def scenario(browser, initial):
    page = browser.new_page(viewport={"width": 320, "height": 580}, locale="ru-RU")
    page.add_init_script(FIXTURE.replace("INITIAL", json.dumps(initial)))
    page.goto(POPUP)
    expect(page.locator("#registration-panel")).to_be_visible()
    return page


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        p = scenario(browser, {"state": "locked", "maxLength": 20, "mailCodeAvailable": True})
        p.locator("#registration-unlock-password").fill("account-test")
        p.locator("#registration-vault-key").fill("x" * 43)
        p.locator("#registration-unlock-code").fill("123456")
        p.locator("#registration-unlock-code").press("Enter")
        field = p.locator("#registration-password")
        expect(field).to_be_visible()
        expect(p.locator("#registration-vault-key")).to_have_value("")
        expect(field).to_have_attribute("type", "password")
        assert len(field.input_value()) == 20
        p.locator("#registration-length").fill("16")
        assert len(field.input_value()) == 16
        p.locator("#registration-reveal").click()
        expect(field).to_have_attribute("type", "text")
        old = field.input_value()
        p.locator("#registration-regenerate").click()
        assert field.input_value() != old
        p.locator("#registration-symbols").uncheck()
        assert field.input_value().isalnum()
        p.locator("#registration-length").fill("21")
        expect(p.locator("#registration-apply")).to_be_disabled()
        p.locator("#registration-length").fill("18")
        assert p.evaluate("fixture.calls.map(x=>x.action)") == [
            "status", "popup-save-state", "registration-code-state", "registration-state", "registration-unlock"]
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert p.evaluate("""() => {
          for (const n of [16,24,64]) {
            const samples = new Set(Array.from({length:64}, () => registrationPassword(n,true)));
            if(samples.size!==64 || [...samples].some(s => s.length!==n || !/[A-Z]/.test(s) ||
              !/[a-z]/.test(s) || !/[0-9]/.test(s) || !/[^a-zA-Z0-9]/.test(s))) return false;
          }
          return true;
        }""")
        candidate = field.input_value()
        p.locator("#registration-apply").press("Enter")
        expect(p.locator("#registration-feedback")).to_contain_text("Поля заполнены")
        expect(p.locator("#registration-feedback")).to_contain_text("на шаге подтверждения почты")
        assert p.evaluate("fixture.calls.at(-1).password") == candidate
        expect(field).to_have_value("")
        p.close()

        p = scenario(browser, {"state": "new", "mailCodeAvailable": False})
        candidate = p.locator("#registration-password").input_value()
        p.locator("#registration-email").click()
        expect(p.locator("#registration-apply")).to_be_hidden()
        p.locator("#create").click()
        expect(p.locator("#address")).to_have_value("issued@alias.test")
        p.locator("#registration-email").click()
        expect(p.locator("#registration-address")).to_have_text("issued@alias.test")
        assert p.locator("#registration-password").input_value() == candidate
        p.locator("#registration-apply").click()
        expect(p.locator("#registration-feedback")).to_contain_text("Поля заполнены")
        expect(p.locator("#registration-feedback")).to_contain_text("Подстановка кода пока недоступна")
        assert p.evaluate("fixture.calls.at(-1).expectedId") == "card-from-email"
        p.locator("#registration-lock").click()
        expect(p.locator("#registration-auth")).to_be_visible()
        p.close()

        for outcome in ("stale", "saved-only"):
            p = scenario(browser, {"state": "new", "outcome": outcome})
            p.locator("#registration-apply").click()
            expect(p.locator("#registration-reuse")).to_be_visible()
            expect(p.locator("#registration-password")).to_have_value("")
            p.locator("#registration-reuse").click()
            expect(p.locator("#registration-feedback")).to_contain_text("Поля заполнены")
            p.close()

        p = scenario(browser, {"state": "new", "maxLength": 15})
        expect(p.locator("#registration-note")).to_contain_text("16 до 64")
        expect(p.locator("#registration-apply")).to_be_hidden()
        p.close()
        browser.close()
        print("PASS registration generator, bounds, groups, read-only preview, confirmation, stale state and reuse")


if __name__ == "__main__":
    run()
