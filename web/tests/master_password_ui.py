"""Exercise the cabinet's local master password on a disposable account and browser profile."""
import hashlib
import json
import os
import secrets
import tempfile

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from playwright.sync_api import expect, sync_playwright

from chrome_import_ui import API, KEY_ID, OLD_SECRET, VAULT_KEY, seed
from chromium_registration import CABINET, verified_account
from contact_tools import fits_mobile
from loopback import local_only
from vault_fixture import decode, new_vault, passwords

SLOT = "ukrytie:local-key:v1:" + KEY_ID


def stored(page):
    return page.evaluate("slot => localStorage.getItem(slot)", SLOT)


def verify_record(raw, password):
    record = json.loads(raw)
    assert set(record) == {"v", "keyId", "salt", "nonce", "ciphertext"}
    assert record["v"] == 1 and record["keyId"] == KEY_ID
    aad = json.dumps(["ukrytie:local-key", 1, "web:" + CABINET, KEY_ID], separators=(",", ":")).encode()
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), decode(record["salt"]), 1_000_000, 32)
    assert AESGCM(key).decrypt(decode(record["nonce"]), decode(record["ciphertext"]), aad) == decode(VAULT_KEY)


def settings(page, password):
    page.goto(CABINET + "/#/settings")
    page.get_by_role("button", name="Ключ хранилища", exact=True).click()
    panel = page.get_by_role("dialog")
    auth = panel.get_by_label("Пароль от Твина")
    expect(auth.or_(panel.get_by_role("button", name="Разблокировать", exact=True))
           .or_(panel.get_by_role("button", name="Заблокировать", exact=True))).to_be_visible()
    if auth.is_visible():
        auth.fill(password)
        panel.get_by_role("button", name="Открыть данные").click()
    return panel


def set_master(panel, new, repeat):
    panel.get_by_label("Ключ хранилища", exact=True).fill(VAULT_KEY)
    panel.get_by_label("Новый мастер-пароль", exact=True).fill(new)
    panel.get_by_label("Повторите мастер-пароль", exact=True).fill(repeat)
    panel.get_by_role("button", name="Сохранить мастер-пароль", exact=True).click()


def unlock(panel, password):
    panel.get_by_label("Мастер-пароль", exact=True).fill(password)
    panel.get_by_role("button", name="Разблокировать", exact=True).click()


def run():
    first, second = secrets.token_urlsafe(22), secrets.token_urlsafe(24)
    sensitive = [first, second, VAULT_KEY, OLD_SECRET]
    requests = []
    with tempfile.TemporaryDirectory(prefix="local-master-") as profile, sync_playwright() as pw, \
            httpx.Client(timeout=10, trust_env=False) as client:
        email, password = verified_account(client)
        headers, ident = seed(client, email, password)
        path = API + "/identities/" + ident + "/vault"
        before = client.get(path, headers=headers).raise_for_status().json()

        def launch():
            ctx = pw.chromium.launch_persistent_context(
                profile, executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),
                locale="ru-RU", viewport={"width": 360, "height": 800})
            local_only(ctx)
            ctx.set_default_timeout(9000)
            ctx.on("request", lambda r: requests.append((r.url, r.headers, r.post_data)))
            assert ctx.request.post(API + "/auth/login", headers={"Origin": CABINET},
                                    data={"email": email, "password": password}).ok
            return ctx

        ctx = launch()
        try:
            page = ctx.new_page()
            panel = settings(page, password)
            panel.get_by_role("checkbox", name="Включить мастер-пароль в этом браузере").check()
            fits_mobile(page, panel)
            set_master(panel, "too short", "too short")
            expect(panel.get_by_role("alert")).to_contain_text("12 до 256")
            set_master(panel, first, first + "typo")
            expect(panel.get_by_role("alert")).to_contain_text("не совпадают")
            assert stored(page) is None
            set_master(panel, first, first)
            expect(panel.get_by_text("В этом браузере включена", exact=False)).to_be_visible()
            fits_mobile(page, panel)
            saved = stored(page)
            verify_record(saved, first)
            after = client.get(path, headers=headers).raise_for_status().json()
            assert after["version"] == before["version"] + 1
            assert not after["username"] and after["login_box"]
            assert passwords(VAULT_KEY, ident, after) == [OLD_SECRET]
        finally:
            ctx.close()
        ctx = launch()
        try:
            page = ctx.new_page()
            panel = settings(page, password)
            unlock(panel, first + "wrong")
            expect(panel.get_by_role("alert")).to_contain_text("не подошёл")
            expect(panel.get_by_label("Мастер-пароль", exact=True)).to_have_value("")
            assert stored(page) == saved
            unlock(panel, first)
            lock = panel.get_by_role("button", name="Заблокировать", exact=True)
            expect(lock).to_be_visible()
            page.keyboard.press("Escape")
            page.goto(CABINET + "/#/contacts")
            page.get_by_role("button", name="Открыть контакт Сохранённый аккаунт").click()
            panel.get_by_role("button", name="Вход", exact=True).click()
            panel.get_by_role("button", name="Показать пароль", exact=True).click()
            expect(panel.get_by_text(OLD_SECRET, exact=True)).to_be_visible()
            print("PASS restart, master password, wrong password, independent decrypt and real card", flush=True)

            other = ctx.new_page()
            change = settings(other, password)
            unlock(change, first)
            change.get_by_role("button", name="Изменить мастер-пароль").click()
            set_master(change, second, second)
            expect(change.get_by_role("button", name="Заблокировать", exact=True)).to_be_visible()
            expect(panel.get_by_label("Мастер-пароль", exact=True)).to_be_visible()
            expect(panel.get_by_text(OLD_SECRET, exact=True)).to_have_count(0)
            other.close()
            verify_record(stored(page), second)
            unlock(panel, first)
            expect(panel.get_by_role("alert")).to_contain_text("не подошёл")
            unlock(panel, second)
            lock.click()
            page.keyboard.press("Escape")
            panel = settings(page, password)
            panel.get_by_role("button", name="Ввести ключ хранилища").click()
            panel.get_by_label("Ключ хранилища", exact=True).fill(VAULT_KEY)
            panel.get_by_role("button", name="Разблокировать", exact=True).click()
            panel.get_by_role("button", name="Отключить мастер-пароль").click()
            remove = panel.get_by_role("button", name="Удалить локальную копию")
            panel.get_by_label("Ключ хранилища", exact=True).fill(new_vault()[0])
            remove.click()
            expect(panel.get_by_role("alert")).to_contain_text("не подходит")
            assert stored(page) is not None
            panel.get_by_label("Ключ хранилища", exact=True).fill(VAULT_KEY)
            remove.click()
            lock.click()
            expect(panel.get_by_label("Ключ хранилища", exact=True)).to_be_visible()
            assert stored(page) is None
            assert client.get(path, headers=headers).json() == after
            assert all(secret not in repr(requests) and secret not in saved for secret in sensitive)
            print("PASS cross-tab lock, change, fallback, removal, no outgoing secrets or changes after the private upgrade", flush=True)
        finally:
            ctx.close()


if __name__ == "__main__":
    run()
