"""Verify a user-selected synthetic Chrome CSV against the loopback Compose cabinet."""
import csv
import io
import json
import os
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright

from chromium_registration import CABINET, verified_account
from contact_tools import fits_mobile
from loopback import local_only
from vault_fixture import new_vault, encrypt_box, passwords


VAULT_KEY, KEY_ID = new_vault()
API = CABINET + "/api/v1"
SITE = "https://csv-shop.example.test:8443"
OLD_HOST = "old-import.example.test"
OLD_SECRET = "test-old-vault-secret"
PASSWORD = ' SENSITIVE_PASS_1_пароль,"one" '
ROWS = [
    ["Рабочий, магазин", SITE + "/PRIVATE_PATH?q=PRIVATE_QUERY", "Login-1", PASSWORD, "PRIVATE_NOTE\r\nвторая строка"],
    ["Личный аккаунт", SITE + "/login", "Login-2", "SENSITIVE_PASS_2", ""],
    ["Повтор первого", SITE + "/another", "Login-1", "SENSITIVE_PASS_3", ""],
    ["Старый профиль", "https://" + OLD_HOST + "/", "AlreadySaved", "SENSITIVE_PASS_4", ""],
    ["Запись приложения", "android://app.helper", "unused", "SENSITIVE_PASS_5", ""],
]


def fixture(rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["name", "url", "username", "password", "note"])
    writer.writerows(rows)
    return {"name": "sample-chrome.csv", "mimeType": "text/csv", "buffer": buffer.getvalue().encode("utf-8-sig")}


def seed(client, email, password):
    origin = {"Origin": CABINET}
    auth = client.post(API + "/auth/login", json={"email": email, "password": password}, headers=origin)
    headers = {**origin, "X-CSRF-Token": auth.raise_for_status().json()["csrf_token"]}
    client.post(API + "/auth/step-up", headers=headers, json={"password": password}).raise_for_status()
    client.post(API + "/vault/key", headers=headers, json={"key_id": KEY_ID, "items": []}).raise_for_status()
    existing = client.post(API + "/identities", headers=headers, json={"label": "Сохранённый аккаунт",
                           "site_host": OLD_HOST}).raise_for_status().json()["id"]
    client.patch(API + "/identities/" + existing + "/vault", headers=headers,
                 json={"version": 0, "username": "AlreadySaved", "box": encrypt_box(VAULT_KEY, existing, 1, OLD_SECRET)}).raise_for_status()
    return headers, existing


def contacts(client):
    return client.get(API + "/identities").raise_for_status().json()


def reveal(client, ident, headers):
    reply = client.get(API + "/identities/" + ident + "/vault", headers=headers).raise_for_status()
    return passwords(VAULT_KEY, ident, reply.json())[0]


def preview(dialog, account_password, rows):
    dialog.locator('input[type="file"]').set_input_files(fixture(rows))
    heading = dialog.get_by_role("heading", name="Предпросмотр импорта")
    unlock = dialog.get_by_label("Пароль от Твина")
    expect(heading.or_(unlock)).to_be_visible(timeout=12000)
    if unlock.is_visible():
        unlock.fill(account_password)
        dialog.get_by_role("button", name="Подтвердить", exact=True).click()
    expect(heading).to_be_visible()


def check_network(requests):
    assert any(urlsplit(url).path.endswith("/vault/private/index") for url, _ in requests)
    for url, payload in requests:
        for marker in ["SENSITIVE_PASS_", "PRIVATE_PATH", "PRIVATE_QUERY", "PRIVATE_NOTE", "android://"]:
            assert marker not in url and marker not in payload, "Private CSV fields escaped the local preview"
        assert not urlsplit(url).path.endswith("/imports/chrome/commit")
        assert not urlsplit(url).path.endswith("/imports/chrome/preview")
        for row in ROWS:
            assert row[2] not in url and row[2] not in payload


def check_ui(client, page, email, password):
    headers, existing = seed(client, email, password)
    page.goto(CABINET + "/#demo/cards")
    launch = page.get_by_role("button", name="Импорт CSV", exact=True)
    launch.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Войти в аккаунт").click()
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль", exact=True).fill(password)
    page.get_by_role("button", name="Войти", exact=True).click()
    auth = dialog.get_by_label("Пароль от Твина")
    key = dialog.get_by_label("Ключ хранилища", exact=True)
    expect(auth.or_(key)).to_be_visible()
    if auth.is_visible():
        auth.fill(password)
        dialog.get_by_role("button", name="Открыть данные").click()
    key.fill(VAULT_KEY)
    dialog.get_by_role("button", name="Разблокировать", exact=True).click()
    expect(dialog.get_by_role("button", name="Выбрать CSV-файл")).to_be_visible()

    requests = []
    page.on("request", lambda request: requests.append((request.url, request.post_data or "")))
    preview(dialog, password, ROWS)
    expect(dialog.locator('.chrome-import-counts[role="status"]')).to_contain_text("Новые — 2 · Дубли — 2 · Ошибки — 1")
    expect(dialog.get_by_text("Дубль в файле", exact=False)).to_have_count(1)
    expect(dialog.get_by_text("Уже в кабинете", exact=True)).to_have_count(1)
    expect(dialog.get_by_role("checkbox")).to_have_count(2)
    for marker in ("SENSITIVE_PASS_", "PRIVATE_PATH", "PRIVATE_NOTE", "PRIVATE_QUERY"):
        assert marker not in dialog.inner_text()
    check_network(requests)
    assert contacts(client)["quota"]["used"] == 1
    fits_mobile(page, dialog)
    dialog.get_by_role("button", name="Отмена").click()
    expect(dialog).to_have_count(0)
    assert len(contacts(client)["items"]) == 1 and reveal(client, existing, headers) == OLD_SECRET
    print("PASS preview, concealed secrets, duplicate and invalid statuses, cancel without writes and mobile layout", flush=True)

    launch.click()
    preview(dialog, password, ROWS)
    dialog.get_by_role("listitem").filter(has_text="Личный аккаунт").get_by_role("checkbox").uncheck()
    submit = dialog.get_by_role("button", name="Импортировать (1)", exact=True)
    expect(submit).to_be_enabled()
    check_network(requests)
    submit.click()
    dialog.get_by_role("button", name="Зашифровать и импортировать (1)", exact=True).click()
    expect(dialog.get_by_role("heading", name="Результат импорта")).to_be_visible()
    expect(dialog.locator('.chrome-import-counts[role="status"]')).to_contain_text("Создано карточек — 1")
    expect(dialog.locator('.chrome-import-counts[role="status"]')).to_contain_text("Пропущено по выбору — 1")
    commits = [json.loads(payload)["rows"] for url, payload in requests if urlsplit(url).path.endswith("/imports/chrome/private")]
    assert len(commits) == 1 and len(commits[0]) == 1
    selected = commits[0][0]
    assert selected["row"] == 2 and selected["origin"] == SITE and selected["box"]["version"] == 1
    assert set(selected) == {"row", "name", "origin", "login_box", "box"}
    assert selected["login_box"]["id"] == selected["box"]["id"]
    assert selected["login_box"]["nonce"] != selected["box"]["nonce"]
    check_network(requests)
    assert all("SENSITIVE_PASS_" not in payload and VAULT_KEY not in payload for _, payload in requests)
    entries = contacts(client)
    assert entries["quota"]["used"] == 2 and len(entries["items"]) == 2
    created = next(item for item in entries["items"] if item["id"] != existing)
    assert created["label"] == ROWS[0][0] and created["login_origin"] == SITE
    assert reveal(client, created["id"], headers) == PASSWORD
    assert reveal(client, existing, headers) == OLD_SECRET
    assert "SENSITIVE_PASS_" not in dialog.inner_text()
    dialog.get_by_role("button", name="Готово").click()
    expect(page.get_by_role("button", name="Открыть контакт " + ROWS[0][0])).to_be_visible()

    launch.click()
    preview(dialog, password, [ROWS[0]])
    expect(dialog.locator('.chrome-import-counts[role="status"]')).to_contain_text("Новые — 0 · Дубли — 1")
    expect(dialog.get_by_role("checkbox")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Импортировать (0)")).to_be_disabled()
    assert contacts(client)["quota"]["used"] == 2
    print("PASS selected-only import, exact saved password and origin, preserved existing entry, repeat skipped", flush=True)


def run():
    with httpx.Client(timeout=10, trust_env=False) as client, sync_playwright() as pw:
        email, password = verified_account(client)
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            page = browser.new_page(viewport={"width": 360, "height": 800}, locale="ru-RU", reduced_motion="reduce")
            page.set_default_timeout(12000)
            local_only(page.context)
            check_ui(client, page, email, password)
        finally:
            browser.close()


if __name__ == "__main__":
    run()
