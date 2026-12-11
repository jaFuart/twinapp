"""Verify that the actual toolbar issues one alias, saves one password and fills the signup."""
from playwright.sync_api import expect

from extension_action import toolbar_popup


def check_generator(ctx, shop, base, site, account_password):
    api = base + "/api/v1"
    contacts = lambda: ctx.request.get(api + "/identities").json()
    headers = {"Origin": base, "X-CSRF-Token": ctx.request.get(api + "/me").json()["csrf_token"]}
    assert ctx.request.post(api + "/auth/step-up", headers=headers, data={"password": account_password}).ok
    shop.goto(site + "/register/password")
    shop.bring_to_front()
    first = shop.locator("#new-password")
    second = shop.locator("#repeat-password")
    email = shop.get_by_label("Электронная почта")
    assert not contacts()["items"]

    with toolbar_popup(ctx, shop) as popup:
        popup.click("#registration-unlock-password")
        popup.command("Input.insertText", {"text": account_password})
        popup.click("#registration-unlock")
        popup.wait("document.querySelector('#registration-apply').getClientRects().length", "registration generator")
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
    assert ctx.request.get(path).json()["username"] == alias
    history = ctx.request.post(path + "/reveal", headers=headers, data={"field": "history"})
    assert history.ok and [row["value"] for row in history.json()["items"]] == [password]

    shop.reload()
    expect(shop.locator('[data-ukrytie-form="register"][data-ukrytie-state="active"]')).to_have_count(1)
    with toolbar_popup(ctx, shop) as popup:
        popup.click("#registration-reuse")
        popup.wait("document.querySelector('#registration-feedback').textContent.includes('Поля заполнены')",
                   "refilled signup from the same card")
    expect(first).to_have_value(password)
    assert second.input_value() == password and email.input_value() == alias
    assert contacts()["quota"]["used"] == 1
    print("PASS local password regeneration, signup fills three fields, one alias and vault, exact re-fill", flush=True)
    return alias
