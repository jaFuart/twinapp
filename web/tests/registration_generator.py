"""Verify that the actual toolbar issues one alias, saves one password and fills the signup."""
from playwright.sync_api import expect

from extension_action import toolbar_popup
from vault_fixture import passwords


def check_generator(ctx, shop, base, site, account_password, vault_key, master):
    api = base + "/api/v1"
    contacts = lambda: ctx.request.get(api + "/identities").json()
    headers = {"Origin": base, "X-CSRF-Token": ctx.request.get(api + "/me").json()["csrf_token"]}
    shop.goto(site + "/register/password")
    shop.bring_to_front()
    first = shop.locator("#new-password")
    second = shop.locator("#repeat-password")
    email = shop.get_by_label("Электронная почта")
    assert not contacts()["items"]

    with toolbar_popup(ctx, shop) as popup:
        popup.click("#registration-unlock-password")
        popup.command("Input.insertText", {"text": account_password})
        popup.evaluate("""(() => {
            const mode = document.querySelector('#registration-vault-mode');
            mode.value = 'set';
            mode.dispatchEvent(new Event('change', {bubbles:true}));
        })()""")
        popup.click("#registration-vault-key")
        popup.command("Input.insertText", {"text": vault_key})
        for field in ("#registration-master-password", "#registration-master-confirm"):
            popup.click(field)
            popup.command("Input.insertText", {"text": master})
        popup.click("#registration-unlock")
        popup.wait("document.querySelector('#registration-apply').getClientRects().length", "registration generator")
        storage = popup.command("Runtime.evaluate", {
            "awaitPromise": True, "returnByValue": True,
            "expression": """Promise.all([chrome.storage.local.get(null),chrome.storage.session.get(null)])
                             .then(([data, session]) => [data['wrappedVault:' + data.linkedAccount.id],
                                                        JSON.stringify([data, session])])""",
        })["result"]["value"]
        assert set(storage[0]) == {"v", "ciphertext", "nonce", "keyId", "salt"}
        assert vault_key not in storage[1] and master not in storage[1]
        initial = popup.evaluate("document.querySelector('#registration-password').value")
        assert len(initial) == 24
        popup.click("#registration-regenerate")
        password = popup.evaluate("document.querySelector('#registration-password').value")
        assert password != initial and len(password) == 24
        assert not contacts()["items"] and first.input_value() == second.input_value() == ""
        popup.click("#registration-apply")
        popup.wait("document.querySelector('#registration-feedback').textContent.includes('Поля заполнены')",
                   "saved signup and filled form")
        assert first.input_value() == second.input_value() == password
        alias = email.input_value()
        assert alias and shop.url == site + "/register/password"

    cards = contacts()
    assert len(cards["items"]) == 1 and cards["quota"]["used"] == 1
    card, = cards["items"]
    assert card["email_alias"]["address"] == alias
    path = api + "/identities/" + card["id"] + "/vault"
    vault = ctx.request.get(path)
    assert vault.json()["uses_alias"] is True and not vault.json()["username"]
    assert vault_key not in vault.text() and password not in vault.text()
    assert passwords(vault_key, card["id"], vault.json()) == [password]
    assert ctx.request.post(path + "/reveal", headers=headers, data={"field": "history"}).status == 422

    shop.reload()
    expect(shop.locator('[data-ukrytie-form="register"][data-ukrytie-state="active"]')).to_have_count(1)
    with toolbar_popup(ctx, shop) as popup:
        popup.click("#registration-reuse")
        popup.wait("document.querySelector('#registration-feedback').textContent.includes('Поля заполнены')",
                   "refilled signup from the same card")
    expect(first).to_have_value(password)
    assert second.input_value() == password and email.input_value() == alias
    assert contacts()["quota"]["used"] == 1
    print("PASS master password setup, encrypted local key, signup generator, one alias and exact re-fill", flush=True)
    return alias
