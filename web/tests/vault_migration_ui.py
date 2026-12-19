"""Repeatable test of interrupted migrations using the local UI and synthetic API responses."""
import os
import secrets
import uuid
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from vault_fixture import new_vault, passwords


def run(browser, competing=False, blocked=False):
    page = browser.new_page(locale="ru-RU", viewport={"width": 360, "height": 800})
    page.set_default_timeout(6000)
    page.clock.install()
    if blocked:
        page.add_init_script("""Storage.prototype.setItem = function() {
          throw new DOMException('Temporary profile', 'QuotaExceededError');
        }""")
    account = {"email": "migration@example.test", "csrf_token": "test-only"}
    fixtures = {
        "/me": account, "/me/reminders": {"items": []},
        "/identities": {"items": [], "quota": {"used": 2, "limit": 3}},
        "/me/subscription": {"name": "Free", "plan_id": "free-v1"},
        "/me/forwarding": {"address": None}, "/plans": {"items": []},
        "/messages": {"items": []}, "/me/sessions": {"items": []}, "/me/extensions": {"items": []},
    }
    old = [{"id": str(uuid.uuid4()), "version": 2, "passwords": [
        {"value": secrets.token_urlsafe(16), "set_at": i} for i in (20, 10)
    ]} for _ in range(2)]
    config = {"key_id": None, "legacy_count": len(old)}
    other_key, other_id = new_vault()
    commits, reads, requests = [], [], []

    def respond(route):
        req = route.request
        path = urlparse(req.url).path.removeprefix("/api/v1")
        requests.append((req.url, req.headers, req.post_data))
        if path == "/vault/private/prepare":
            return route.fulfill(json={"ready": True, "key_id": config["key_id"], "items": []})
        if path == "/vault/key/legacy":
            reads.append(req.method)
            return route.fulfill(json={"legacy": old})
        if path == "/vault/key":
            if req.method == "GET":
                return route.fulfill(json=config)
            commits.append(req.post_data_json)
            if competing:
                config.update(key_id=other_id, legacy_count=0)
                return route.fulfill(status=409, json={"error": {"code": "VERSION_CONFLICT"}})
            config.update(key_id=commits[0]["key_id"], legacy_count=0)
            return route.abort("connectionreset")
        return route.fulfill(json=fixtures[path])

    page.route("**/api/v1/**", respond)
    page.goto("http://localhost:8080/#/settings")
    page.get_by_role("button", name="Ключ хранилища", exact=True).click()
    dialog = page.get_by_role("dialog", name="Ключ хранилища")
    expect(dialog.get_by_text("Карточек для переноса — 2", exact=False)).to_be_visible()
    dialog.get_by_role("button", name="Создать ключ", exact=True).click()
    key = dialog.locator(".vault-key").inner_text()
    confirm = dialog.get_by_label("Вставьте сохранённую копию ключа")
    confirm.fill(other_key)
    submit = dialog.get_by_role("button", name="Зашифровать и перенести")
    submit.click()
    expect(dialog.get_by_role("alert")).to_contain_text("Копия не совпадает")
    assert not reads and not commits
    confirm.fill(key)
    master = secrets.token_urlsafe(20)
    dialog.get_by_role("checkbox", name="Включить мастер-пароль в этом браузере").check()
    dialog.get_by_label("Новый мастер-пароль", exact=True).fill(master)
    dialog.get_by_label("Повторите мастер-пароль", exact=True).fill(master)
    submit.click()
    key_field = dialog.get_by_label("Ключ хранилища", exact=True)
    if competing:
        expect(dialog.get_by_role("alert")).to_contain_text("другой вкладке")
        expect(dialog.locator(".vault-key")).to_have_count(0)
        key_field.fill(other_key)
        dialog.get_by_role("button", name="Разблокировать", exact=True).click()
    lock = dialog.get_by_role("button", name="Заблокировать", exact=True)
    expect(lock).to_be_visible()
    if blocked:
        expect(dialog.get_by_role("alert")).to_contain_text("Браузер запретил")
    assert reads == ["POST"] and len(commits) == 1
    assert len(commits[0]["items"]) == len(old)
    for item, source in zip(commits[0]["items"], old):
        assert item["version"] == source["version"]
        assert passwords(key, source["id"], {"box": item["box"], "version": 3}) == [
            entry["value"] for entry in source["passwords"]
        ]
    page.clock.fast_forward(601_000)
    persisted = not (competing or blocked)
    prompt = dialog.get_by_label("Мастер-пароль", exact=True) if persisted else key_field
    expect(prompt).to_be_visible()
    expect(prompt).to_have_value("")
    stored = page.evaluate("JSON.stringify([localStorage,sessionStorage,document.cookie])")
    assert ("ukrytie:local-key:v1:" in stored) == persisted
    for secret in [key, other_key, master, *(entry["value"] for data in old for entry in data["passwords"])]:
        assert secret not in repr(requests) and secret not in stored
    if blocked:
        key_field.fill(key)
        dialog.get_by_role("button", name="Разблокировать", exact=True).click()
        expect(lock).to_be_visible()
    page.close()
    print("PASS", "blocked storage" if blocked else "parallel setup" if competing else "lost response",
          "and automatic vault lock")


if __name__ == "__main__":
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            run(chromium)
            run(chromium, competing=True)
            run(chromium, blocked=True)
        finally:
            chromium.close()
