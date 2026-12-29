"""Check the public site, mask workflow and recovery on the loopback test stack."""
import os
import re
from urllib.parse import urlparse

import httpx
from playwright.sync_api import expect, sync_playwright

from chromium_registration import CABINET, verified_account
from loopback import local_only


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def check_site(page):
    page.goto(CABINET)
    expect(page.get_by_role("group", name="Интерактивный пульт Твина")).to_be_visible()
    expect(page.locator("html")).to_have_attribute("data-theme", "iris")
    button(page, "Возможности").click()
    page.locator('.pc-dropdown [href="#feature/password"]').click()
    expect(page).to_have_url(CABINET + "/#feature/password")
    page.get_by_role("link", name="Твин — на сайт").first.click()
    expect(page.get_by_role("group", name="Интерактивный пульт Твина")).to_be_visible()
    pad = page.get_by_role("group", name="Интерактивный пульт Твина")
    panel = page.get_by_role("dialog")
    for mode in ("Пароли", "Маски", "Подписки", "Защита", "Коды"):
        button(pad, mode).click()
        expect(button(pad, mode)).to_have_attribute("aria-pressed", "true")
    button(pad, "Переключить сайт").click()
    pad.get_by_role("button", name=re.compile("^Открыть · Коды · Яндекс")).click()
    expect(panel.get_by_role("link", name="Открыть письмо")).to_have_attribute("href", "#demo/inbox/intro-0")
    button(panel, "Закрыть").click()
    expect(page.get_by_role("group", name="Цвет фона")).to_have_count(0)
    expect(button(page, "Звук клавиш")).to_be_visible()
    button(page, "Помощь").click()
    expect(page.get_by_role("link", name="Оформление", exact=True)).to_have_count(0)
    button(page, "Помощь").click()
    page.get_by_role("link", name="Открыть демо", exact=True).first.click()
    expect(page.get_by_role("button", name="Демо-профиль")).to_be_visible()
    page.keyboard.press("d")
    panel.locator(".swatch").filter(has_text="Хвоя").click()
    button(panel, "Готово").click()
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "pine")
    page.keyboard.press("d")
    button(panel, "Вернуть исходное оформление").click()
    button(panel, "Готово").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "iris")
    page.get_by_role("link", name="Твин — на сайт").first.click()
    print("PASS public brand, pult navigation, account preferences, reset")


def create_from_site(page, email, password, calls):
    host = "iris.example.test"
    button(page, "Добавить сайт").first.click()
    page.get_by_label("Название или адрес сайта").fill("https://" + host + "/signup?discard=this")
    button(page.get_by_role("dialog"), "Продолжить").click()
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль", exact=True).fill(password)
    button(page, "Войти").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_label("Название", exact=True)).to_have_value(host)
    expect(dialog.get_by_label(re.compile("^Сайт"))).to_have_value(host)
    expect(dialog.get_by_label(re.compile("^Предложить пароль"))).to_be_checked()
    assert all("discard=this" not in request and host not in request for request in calls)
    button(dialog, "Создать маску").click()
    unlock = dialog.get_by_label("Пароль от Твина")
    create = button(dialog, "Создать ключ")
    expect(unlock.or_(create)).to_be_visible()
    if unlock.is_visible():
        unlock.fill(password)
        button(dialog, "Открыть данные").click()
    create.click()
    key = dialog.locator(".vault-key").inner_text()
    assert len(key) == 43
    dialog.get_by_label("Вставьте сохранённую копию ключа").fill(key)
    button(dialog, "Включить шифрование").click()
    login = dialog.get_by_label("Логин на сайте").input_value()
    generated = dialog.get_by_label("Пароль сайта", exact=True).input_value()
    assert "@" in login and len(generated) >= 20
    button(dialog, "Сохранить данные").click()
    expect(button(dialog, "Изменить данные")).to_be_visible()
    button(dialog, "Почта").click()
    assert dialog.locator(".address-box code").inner_text() == login
    assert all(secret not in body for secret in (key, generated) for body in calls)
    assert all("discard=this" not in body for body in calls)
    print("PASS site to sign-in to mask, generated password, encrypted save with exact alias")
    return host


def organize(page, host):
    card = button(page, "Открыть контакт " + host)
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Категория маски").select_option(label="Работа")
    button(dialog, "В избранное").click()
    button(dialog, "Закрыть карточку").click()
    page.reload()
    page.locator('.ds-ribbon a[href="#app/fav"]').click()
    card.click()
    expect(dialog.get_by_label("Категория маски")).to_have_value("Работа")
    button(dialog, "Скрыть маску").click()
    expect(card).to_have_count(0)
    page.keyboard.press("Control+k")
    expect(dialog.get_by_text(host, exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    page.locator('.ds-ribbon a[href="#app/ignored"]').click()
    card.click()
    button(dialog, "Вернуть в список").click()
    page.locator('.ds-ribbon a[href="#app/cards"]').click()
    card.click()
    button(dialog, "В корзину").click()
    expect(dialog.get_by_text(re.compile("Корзина синхронизируется на всех устройствах"))).to_be_visible()
    button(dialog, "В корзину").click()
    expect(card).to_have_count(0)
    page.locator('.ds-ribbon a[href="#app/trash"]').click()
    card.click()
    button(dialog, "Восстановить").click()
    page.locator('.ds-ribbon a[href="#app/cards"]').click()
    card.click()
    expect(dialog.locator("summary").get_by_text("Отключён", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    print("PASS folder, favourite, category, trash confirmation, restore without automatic reactivation")


def recover(page, password, host):
    page.goto(CABINET + "/#app/data")
    button(page, "Удалить аккаунт").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Подтвердите пароль").fill(password)
    dialog.get_by_role("checkbox").check()
    button(dialog, "Подтвердить").click()
    expect(button(page, "Отменить удаление")).to_be_visible()
    page.reload()
    page.get_by_label("Подтвердите пароль").fill(password)
    button(page, "Отменить удаление").click()
    expect(button(page, "Удалить аккаунт")).to_be_visible()
    page.goto(CABINET + "/#/contacts")
    expect(button(page, "Открыть контакт " + host)).to_be_visible()
    print("PASS restricted session, cancellation after reload and legacy contacts URL")


def run():
    assert CABINET == "http://localhost:8080"
    with sync_playwright() as pw, httpx.Client(timeout=10, trust_env=False) as client:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        page = browser.new_page(locale="ru-RU", reduced_motion="reduce", service_workers="block")
        local_only(page.context)
        page.set_default_timeout(10000)
        calls, errors = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda r: calls.append(r.url + (r.post_data or ""))
                if urlparse(r.url).path.startswith("/api/") else None)
        check_site(page)
        assert not calls
        email, password = verified_account(client)
        host = create_from_site(page, email, password, calls)
        organize(page, host)
        recover(page, password, host)
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    run()
