"""Verify create, update and manual confirmation on the local demo shop."""
import secrets

from playwright.sync_api import expect

from extension_action import toolbar_popup
from vault_fixture import passwords


def check_save_actions(context, shop, base, site, account_password, vault_key, master):
    api = base + "/api/v1"
    login = "save-" + secrets.token_hex(4)
    original, changed = secrets.token_urlsafe(27), secrets.token_urlsafe(27)
    identities = lambda: context.request.get(api + "/identities").json()["items"]
    before = {item["id"] for item in identities()}

    def submit(secret, remember):
        shop.goto(site + "/login/password")
        consent = shop.locator('[data-ukrytie-save="consent"]')
        expect(consent).to_be_visible()
        shop.locator("#login").fill(login)
        shop.locator("#site-password").fill(secret)
        if remember:
            consent.click()
        shop.get_by_role("button", name="Проверить заполнение").click()
        expect(shop.get_by_role("heading", name="Форма заполнена")).to_be_visible()
        expect(shop.locator('[data-ukrytie-save="offer"]')).to_be_visible()

    def edit(secret, captured, selection, outcome, unlock=False):
        with toolbar_popup(context, shop) as popup:
            popup.wait("document.querySelector('#save-panel')?.getClientRects().length", "save offer")
            assert popup.evaluate("document.querySelector('#save-origin').textContent") == site
            if unlock:
                popup.click("#save-unlock-password")
                popup.command("Input.insertText", {"text": account_password})
                assert popup.evaluate("document.querySelector('#save-vault-mode').value") == "master"
                popup.click("#save-master-password")
                popup.command("Input.insertText", {"text": master})
                popup.click("#save-unlock")
            popup.wait("document.querySelector('#save-login-form').getClientRects().length", "login for the site")
            assert popup.evaluate("document.querySelector('#save-login').value") == (login if captured else "")
            if not captured:
                popup.click("#save-login")
                popup.command("Input.insertText", {"text": login})
            popup.click("#save-options")
            popup.wait("document.querySelector('#save-confirm').getClientRects().length", "matching cards")
            assert popup.evaluate("document.querySelector('#save-choice').value") == selection
            assert popup.evaluate("document.querySelector('#save-password').value === ''")
            if not captured:
                popup.click("#save-password")
                popup.command("Input.insertText", {"text": secret})
            popup.click("#save-commit")
            popup.wait("document.querySelector('#save-result').getClientRects().length", "save result")
            assert outcome in popup.evaluate("document.querySelector('#save-outcome').textContent")
        expect(shop.locator('[data-ukrytie-save="offer"]')).to_have_count(0)

    submit(original, remember=True)
    assert {item["id"] for item in identities()} == before
    edit(original, True, "create", "создана", unlock=True)
    created, = [item for item in identities() if item["id"] not in before]
    assert created["login_origin"] == site
    target = api + "/identities/" + created["id"] + "/vault"

    def history():
        response = context.request.get(target)
        assert response.ok
        assert all(value not in response.text() for value in [original, changed, vault_key, login])
        assert response.json()["login_box"]["id"] == created["id"] and not response.json()["username"]
        return passwords(vault_key, created["id"], response.json())

    assert history() == [original]
    submit(changed, remember=True)
    edit(changed, True, created["id"], "обновлён")
    assert history() == [changed, original]
    submit(changed, remember=False)
    edit(changed, False, created["id"], "уже сохранён")
    assert history() == [changed, original]
    assert {item["id"] for item in identities()} == before | {created["id"]}
    print("PASS post-login save, update, manual confirmation, preserved history and no duplicate card", flush=True)
