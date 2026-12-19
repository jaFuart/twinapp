"""Verify the downloadable Chromium extension against the running browser-demo profile.

Run from any directory with web/tests/requirements.txt installed. The test only uses
the local cabinet, its Mailpit, the local shop and a locally fulfilled HTTPS fixture.
"""
import io
import os
import re
import secrets
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright
from extension_action import check_vault_action, load_extension, toolbar_popup
from vault_fixture import encrypt_box, encrypt_login
from loopback import local_only


CABINET = "http://localhost:8080"
SHOP = "http://shop.localhost:8091"
MAILPIT = "http://localhost:8025/api/v1"
ALIAS = re.compile(r"[a-z2-7]{16}@alias\.twin\.test")
TITLE = "Регистрация в учебном магазине"
UNRELATED = "https://separate-shop.example.test"
TEST_TOOLBAR = os.getenv("UKRYTIE_TEST_EXTENSION_ACTION") == "1"


def verified_account(client):
    email = "ext-" + secrets.token_hex(8) + "@private.test"
    password = secrets.token_urlsafe(24)
    headers = {"Origin": CABINET}
    client.post(CABINET + "/api/v1/auth/register", headers=headers, json={
        "email": email, "password": password, "adult_consent": True,
    }).raise_for_status()
    for _ in range(35):
        messages = client.get(MAILPIT + "/messages").raise_for_status().json()["messages"]
        for message in messages:
            if not any(recipient["Address"] == email for recipient in message["To"]):
                continue
            body = client.get(MAILPIT + "/message/" + message["ID"]).raise_for_status().json()["Text"]
            token = re.search(r"#token=([A-Za-z0-9_-]+)", body)[1]
            client.post(CABINET + "/api/v1/auth/verify-email", headers=headers,
                        json={"token": token}).raise_for_status()
            return email, password
        time.sleep(0.35)
    raise RuntimeError("The test account verification email did not reach Mailpit")


def unpack_served_extension(client, folder):
    bundle = client.get(CABINET + "/downloads/twin-chromium.zip").raise_for_status()
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert "manifest.json" in archive.namelist()
        assert all(Path(name).name == name for name in archive.namelist())
        assert archive.testzip() is None
        archive.extractall(folder)


def launch(pw, folder, profile):
    binary = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    args = (["--enable-unsafe-extension-debugging"] if TEST_TOOLBAR
            else [f"--disable-extensions-except={folder}", f"--load-extension={folder}"])
    context = pw.chromium.launch_persistent_context(
        str(profile), channel=None if binary else "chromium", executable_path=binary,
        args=args, ignore_default_args=["--disable-extensions"] if TEST_TOOLBAR else [],
        headless=True, locale="ru-RU", viewport={"width": 1280, "height": 900},
    )
    local_only(context)
    context.set_default_timeout(12000)
    if TEST_TOOLBAR:
        load_extension(context, folder)
    return context


def check_other_forms(ctx, shop):
    sample = ('<html lang="ru"><form method="post"><label for="e">Email</label>'
              '<input type="email" id="e" name="email" autocomplete="username">'
              '<button>Войти</button></form></html>')
    ctx.route(UNRELATED + "/**", lambda route: route.fulfill(
        content_type="text/html; charset=utf-8", body=sample))
    shop.goto(UNRELATED + "/login")
    expect(shop.locator('[data-ukrytie-form="login"][data-ukrytie-state="unseen"]')).to_have_count(1)
    expect(shop.locator("input")).to_have_value("")
    # A site that already supplied an email must keep it.
    ctx.route(SHOP + "/login?filled", lambda route: route.fulfill(
        content_type="text/html; charset=utf-8",
        body=sample.replace('id="e"', 'id="e" value="existing@private.test"')))
    shop.goto(SHOP + "/login?filled")
    expect(shop.get_by_role("button", name="Подставить адрес")).to_be_visible()
    expect(shop.locator("input")).to_have_value("existing@private.test")


def check_password_picker(ctx, shop, account_password, original, headers, vault_key, master):
    from extension_action import check_login_fill_action

    api = CABINET + "/api/v1"
    confirm = ctx.request.post(api + "/auth/step-up", headers=headers, data={"password": account_password})
    assert confirm.ok
    chosen_login = "shop-work-" + secrets.token_hex(4)
    chosen_password = secrets.token_urlsafe(27)
    vault_path = api + "/identities/" + original["id"] + "/vault"
    version = ctx.request.get(vault_path).json()["version"]
    card_version = ctx.request.get(api + "/identities/" + original["id"]).json()["version"]
    personal = encrypt_box(vault_key, original["id"], version + 1, secrets.token_urlsafe(27))
    saved = ctx.request.patch(api + "/identities/" + original["id"] + "/private-vault", headers=headers,
                              data={"version": version, "card_version": card_version, "fields_box": None, "box": personal,
                                    "login_box": encrypt_login(vault_key, original["id"], version + 1, "shop-personal")})
    assert saved.ok
    row = {"row": 2, "name": "Рабочий аккаунт", "origin": SHOP}
    preview = ctx.request.post(api + "/vault/private/index", headers=headers, data={})
    assert preview.ok and len(preview.json()["items"]) == 1
    chosen = encrypt_box(vault_key, str(uuid.uuid4()), 1, chosen_password)
    chosen_login_box = encrypt_login(vault_key, chosen["id"], 1, chosen_login)
    imported = ctx.request.post(api + "/imports/chrome/private", headers=headers, data={
        "snapshot":preview.json()["snapshot"], "rows": [{**row,"box":chosen,"login_box":chosen_login_box}]})
    assert imported.ok and imported.json()["items"][0]["status"] == "created"
    contacts = ctx.request.get(api + "/identities").json()["items"]
    alternate = next(item for item in contacts if item["label"] == row["name"] and item["login_origin"] == SHOP)
    shop.goto(SHOP + "/login/password")
    check_login_fill_action(ctx, shop, account_password, alternate["id"], chosen_login, chosen_password, master)


def fill_registration_email_code(ctx, shop, alias):
    """Stay on the shop while the toolbar retrieves its actual SMTP confirmation."""
    field = shop.get_by_label("Код из письма")
    expect(field).to_have_value("")
    shop.wait_for_load_state("networkidle")
    with toolbar_popup(ctx, shop) as popup:
        initial_tabs = popup.tab_ids()
        popup.wait("document.querySelector('#mail-code-fill')?.getClientRects().length", "email confirmation panel")
        assert popup.evaluate("document.querySelector('#mail-code-address').textContent") == alias
        for _ in range(10):
            popup.click("#mail-code-fill")
            state = popup.wait("""(() => {
                const text = document.querySelector('#mail-code-feedback').textContent;
                if (text.startsWith('Код подставлен')) return 'filled';
                if (document.querySelector('#mail-code-fill').textContent === 'Проверить ещё раз' &&
                    !document.querySelector('#mail-code-fill').disabled) return 'waiting';
            })()""", "confirmation code or delayed mail")
            if state == "filled":
                break
            shop.wait_for_timeout(450)
        assert state == "filled" and popup.tab_ids() == initial_tabs
        code = field.input_value()
        assert re.fullmatch(r"[0-9]{6}", code)
        assert code not in popup.evaluate("document.body.innerText")
    expect(shop.get_by_role("heading", name="Письмо отправлено")).to_be_visible()
    print("PASS real email code filled from the shop's toolbar without opening the inbox or submitting the form", flush=True)


def setup_vault(page, account_password):
    page.goto(CABINET + "/#/settings")
    page.get_by_role("button", name="Ключ хранилища", exact=True).click()
    dialog = page.get_by_role("dialog", name="Ключ хранилища")
    step_up = dialog.get_by_label("Пароль от Твина")
    create = dialog.get_by_role("button", name="Создать ключ", exact=True)
    expect(step_up.or_(create)).to_be_visible()
    if step_up.is_visible():
        step_up.fill(account_password)
        dialog.get_by_role("button", name="Открыть данные").click()
    create.click()
    key = dialog.locator(".vault-key").inner_text()
    assert len(key) == 43
    dialog.get_by_label("Вставьте сохранённую копию ключа").fill(key)
    with page.expect_request(lambda r: r.url.endswith("/vault/key") and r.method == "POST") as setup:
        dialog.get_by_role("button", name="Включить шифрование").click()
    assert key not in setup.value.post_data and setup.value.post_data_json["items"] == []
    dialog.get_by_role("button", name="Заблокировать", exact=True).click()
    expect(dialog.get_by_label("Ключ хранилища", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    return key


def run():
    with tempfile.TemporaryDirectory(prefix="twin-chromium-") as temp, httpx.Client(
            timeout=10, trust_env=False) as client, sync_playwright() as pw:
        folder = Path(temp, "extension")
        profile = Path(temp, "profile")
        unpack_served_extension(client, folder)
        email, password = verified_account(client)
        ctx = launch(pw, folder, profile)
        try:
            shop = ctx.new_page()
            shop.goto(SHOP + "/register")
            with ctx.expect_page() as requested:
                shop.get_by_role("button", name="Подключить Твин").click()
            consent = requested.value
            consent.get_by_label("Электронная почта").fill(email)
            consent.get_by_label("Пароль", exact=True).fill(password)
            consent.get_by_role("button", name="Войти", exact=True).click()
            expect(consent.locator(".pair-code strong")).to_have_text(re.compile(r".+-.+"))
            consent.get_by_role("button", name="Подключить расширение").click()
            expect(consent.get_by_role("heading", name="Подключение подтверждено")).to_be_visible()
            shop.bring_to_front()
            if TEST_TOOLBAR:
                from registration_generator import check_generator
                vault_key = setup_vault(consent, password)
                master = secrets.token_urlsafe(24)
                alias = check_generator(ctx, shop, CABINET, SHOP, password, vault_key, master)
            else:
                shop.get_by_role("button", name="Создать адрес").click()
                expect(shop.get_by_label("Электронная почта")).to_have_value(ALIAS)
                alias = shop.get_by_label("Электронная почта").input_value()
            shop.get_by_role("button", name="Получить письмо").click()
            expect(shop.get_by_role("heading", name="Письмо отправлено")).to_be_visible()
            if TEST_TOOLBAR:
                consent.close()
                fill_registration_email_code(ctx, shop, alias)
            else:
                cabinet = consent
                cabinet.goto(CABINET + "/#/inbox")
                for _ in range(12):
                    if cabinet.get_by_text(TITLE, exact=True).count():
                        break
                    cabinet.get_by_role("button", name="Обновить").click()
                    cabinet.wait_for_timeout(350)
                cabinet.get_by_text(TITLE, exact=True).click()
                expect(cabinet.locator(".letter-body").get_by_text(re.compile("Добро пожаловать! Это письмо отправлено"))).to_be_visible()
                code = cabinet.locator(".mail-code strong").inner_text()
                assert re.fullmatch(r"[0-9]{6}", code)
                shop.get_by_label("Код из письма").fill(code)
            shop.get_by_role("button", name="Подтвердить регистрацию").click()
            expect(shop.get_by_role("heading", name="Регистрация подтверждена")).to_be_visible()
            print("PASS downloaded extension, consent, in-form alias, SMTP inbox and email-code confirmation", flush=True)
        finally:
            ctx.close()

        # Chrome's own form history does not contain the result on a fresh /login form.
        # The extension must retain the association and revalidate it with the API.
        ctx = launch(pw, folder, profile)
        try:
            shop = ctx.new_page()
            shop.goto(SHOP + "/login")
            expect(shop.get_by_label("Электронная почта")).to_have_value(alias)
            expect(shop.get_by_text("Адрес подставлен")).to_be_visible()
            if TEST_TOOLBAR:
                check_vault_action(ctx, shop, alias, CABINET, vault_key)
            check_other_forms(ctx, shop)
            ids = ctx.request.get(CABINET + "/api/v1/identities").json()
            assert len(ids["items"]) == 1 and ids["quota"]["used"] == 1
            identity = ids["items"][0]
            assert identity["email_alias"]["address"] == alias
            csrf = ctx.request.get(CABINET + "/api/v1/me").json()["csrf_token"]
            headers = {"Origin": CABINET, "X-CSRF-Token": csrf}
            if TEST_TOOLBAR:
                check_password_picker(ctx, shop, password, identity, headers, vault_key, master)
                from extension_save import check_save_actions
                check_save_actions(ctx, shop, CABINET, SHOP, password, vault_key, master)
            patch = ctx.request.patch(CABINET + "/api/v1/identities/" + identity["id"] + "/email-settings",
                                      headers=headers, data={"version": identity["version"], "state": "disabled"})
            assert patch.ok
            shop.goto(SHOP + "/login")
            expect(shop.get_by_role("button", name="Адрес отключён")).to_be_visible()
            expect(shop.get_by_label("Электронная почта")).to_have_value("")
            cabinet = ctx.new_page()
            cabinet.goto(CABINET + "/#/settings")
            cabinet.get_by_role("button", name="Данные", exact=True).click()
            cabinet.get_by_role("button", name="Отозвать доступ").click()
            expect(cabinet.get_by_text("Доступ расширения отозван")).to_be_visible()
            shop.bring_to_front()
            shop.reload()
            expect(shop.locator('[data-ukrytie-form="login"][data-ukrytie-state="unlinked"]')).to_have_count(1)
            expect(shop.get_by_label("Электронная почта")).to_have_value("")
            print("PASS persisted autofill after restart, origin isolation, filled field, quota, disabled and revoked access", flush=True)
        finally:
            ctx.close()


if __name__ == "__main__":
    run()
