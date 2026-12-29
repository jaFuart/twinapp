"""Browser acceptance for the authenticated contact tools on the local Compose project.

Run with web/tests/requirements.txt and a Playwright Chromium installation.
Both browser profiles are ephemeral. All messages and calls stay on the local test line.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time

import httpx
from playwright.sync_api import expect, sync_playwright

from chromium_registration import CABINET, verified_account
from loopback import local_only


def fits_mobile(page, panel):
    assert page.viewport_size["width"] == 360
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    bounds = panel.evaluate("""element => {
        const rect = element.getBoundingClientRect();
        return [rect.left, rect.right, element.clientWidth, element.scrollWidth];
    }""")
    assert bounds[0] >= -1 and bounds[1] <= 361 and bounds[3] <= bounds[2] + 1, bounds


def open_card(page, mail, password):
    page.goto(CABINET)
    page.get_by_role("link", name="Войти", exact=True).first.click()
    dialog = page.get_by_role("dialog")
    page.get_by_label("Электронная почта").fill(mail)
    page.get_by_label("Пароль", exact=True).fill(password)
    page.get_by_role("button", name="Войти", exact=True).click()
    expect(page.locator(".cabinet")).to_be_visible()
    expect(dialog).to_have_count(0)
    page.get_by_role("button", name="Добавить сайт", exact=True).first.click()
    label = "Проверка инструментов контакта"
    dialog.get_by_label("Название", exact=True).fill(label)
    dialog.get_by_label(re.compile("^Сайт")).fill("contact-tools.example.test")
    # Real notes are added in the unlocked vault, never in the public card request.
    dialog.get_by_role("button", name="Создать маску", exact=True).click()
    expect(dialog.locator(".address-box code")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Открыть контакт " + label).click()
    alias = dialog.locator(".address-box code").inner_text()
    page.set_viewport_size({"width": 360, "height": 800})
    fits_mobile(page, dialog)
    return dialog, alias


def totp(key, step):
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    off = mac[-1] & 15
    value = int.from_bytes(mac[off:off + 4], "big") & 0x7fffffff
    return f"{value % 1_000_000:06d}"


def vault(page, dialog, password):
    sent = []
    page.on("request", lambda request: sent.append(request.post_data or ""))
    dialog.get_by_role("button", name="Вход", exact=True).click()
    unlock = dialog.get_by_label("Пароль от Твина")
    add_data = dialog.get_by_role("button", name="Добавить данные")
    create = dialog.get_by_role("button", name="Создать ключ", exact=True)
    expect(unlock.or_(create)).to_be_visible()
    if unlock.is_visible():
        unlock.fill(password)
        dialog.get_by_role("button", name="Открыть данные").click()
    create.click()
    private_key = dialog.locator(".vault-key").inner_text()
    assert len(private_key) == 43
    fits_mobile(page, dialog)
    dialog.get_by_label("Вставьте сохранённую копию ключа").fill(private_key)
    dialog.get_by_role("button", name="Включить шифрование").click()
    add_data.click()
    dialog.get_by_role("button", name="Сгенерировать логин").click()
    username = dialog.get_by_label("Логин на сайте").input_value()
    assert username
    dialog.get_by_role("button", name="Сгенерировать пароль").click()
    first = dialog.get_by_label("Пароль сайта", exact=True).input_value()
    assert len(first) >= 20
    key = secrets.token_bytes(20)
    secret = base64.b32encode(key).decode()
    dialog.get_by_label("Ключ TOTP сайта").fill(secret)
    note = "Личная заметка владельца"
    personal = "+7 (900) 000-00-00"
    dialog.get_by_label("Защищённая заметка").fill(note)
    dialog.get_by_label("Телефон", exact=True).fill(personal)
    dialog.get_by_placeholder("Последние 4").fill("0987")
    dialog.get_by_role("button", name="Добавить поле").click()
    dialog.get_by_label("Название поля").fill("Филиал")
    dialog.get_by_label("Значение", exact=True).fill("Отделение 37")
    fits_mobile(page, dialog)
    dialog.get_by_role("button", name="Сохранить данные").click()
    expect(dialog.get_by_text(username, exact=True)).to_be_visible()
    dialog.get_by_role("button", name="Изменить данные").click()
    dialog.get_by_role("button", name="Сгенерировать пароль").click()
    second = dialog.get_by_label("Новый пароль сайта").input_value()
    assert second != first
    dialog.get_by_role("button", name="Сохранить данные").click()
    dialog.get_by_role("button", name="История паролей").click()
    history = dialog.get_by_role("list", name="История паролей").locator("code")
    expect(history).to_have_count(2)
    assert history.all_text_contents() == [second, first]
    dialog.get_by_role("button", name="Заблокировать", exact=True).click()
    expect(history).to_have_count(0)
    key_input = dialog.get_by_label("Ключ хранилища", exact=True)
    key_input.fill(secrets.token_urlsafe(32))
    dialog.get_by_role("button", name="Разблокировать", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("не подходит")
    key_input.fill(private_key)
    dialog.get_by_role("button", name="Разблокировать", exact=True).click()
    dialog.get_by_role("button", name="Показать пароль", exact=True).click()
    expect(dialog.get_by_text(second, exact=True)).to_be_visible()
    for value in (note, personal, "•••• 0987", "Отделение 37"):
        expect(dialog.get_by_text(value, exact=True)).to_be_visible()
    assert all(marker not in body for body in sent for marker in (first, second, private_key, secret, username, note, personal, "Отделение 37"))
    assert not page.evaluate("""values => values.some(secret =>
        JSON.stringify([localStorage, sessionStorage]).includes(secret))""", [first, second, private_key, secret, username, note, personal])
    fits_mobile(page, dialog)
    dialog.get_by_role("button", name="Показать код").click()
    code = dialog.get_by_label("Одноразовый код сайта", exact=True)
    expect(code).to_have_text(re.compile(r"^\d{6}$"))
    step = int(time.time()) // 30
    assert code.text_content() in {totp(key, t) for t in (step - 1, step, step + 1)}
    print("PASS login generator, generated passwords, history, site TOTP and mobile vault", flush=True)


def phone(page, dialog):
    dialog.get_by_role("button", name="Телефон", exact=True).click()
    dialog.get_by_role("button", name="Получить учебный номер").click()
    expect(dialog.get_by_text(re.compile(r"^УЧ-\d+-\d+$"))).to_be_visible()
    dialog.get_by_role("button", name="Получить SMS с кодом").click()
    expect(dialog.get_by_text(re.compile(r"^Код учебного магазина: \d{6}$"))).to_be_visible()
    message = "Получила код учебного магазина"
    dialog.get_by_label("Текст SMS").fill(message)
    dialog.get_by_role("button", name="Отправить SMS").click()
    expect(dialog.get_by_text(message, exact=True)).to_be_visible()
    dialog.get_by_role("button", name="Входящий звонок").click()
    dialog.get_by_role("button", name="Принять", exact=True).click()
    dialog.get_by_role("button", name="Завершить звонок").click()
    expect(dialog.get_by_text("Звонок завершён", exact=True)).to_be_visible()
    fits_mobile(page, dialog)
    print("PASS local test number, incoming verification SMS, outbound SMS, answered and ended call", flush=True)


def sharing(page, dialog, guest, alias):
    dialog.get_by_role("button", name="Поделиться", exact=True).click()
    expect(dialog.get_by_role("checkbox", name=re.compile("Почтовый псевдоним"))).to_be_checked()
    expect(dialog.get_by_role("checkbox", name=re.compile("Название"))).not_to_be_checked()
    expect(dialog.get_by_role("checkbox", name=re.compile("Сайт"))).not_to_be_checked()
    dialog.get_by_label("Срок действия").select_option("1")
    dialog.get_by_role("button", name="Создать ссылку").click()
    field = dialog.get_by_label("Ссылка для получателя")
    expect(field).to_be_visible()
    public_url = field.input_value()
    assert public_url.startswith(CABINET + "/?share=contact#token=")
    fits_mobile(page, dialog)
    recipient = guest.new_page()
    recipient.goto(public_url)
    card = recipient.locator(".shared-card")
    expect(card.get_by_role("heading", name="Контакт по ссылке")).to_be_visible()
    expect(card.locator("dt")).to_have_text(["Почтовый псевдоним"])
    expect(card.locator("dd")).to_have_text([alias])
    assert not guest.cookies()
    fits_mobile(recipient, card)
    dialog.get_by_role("button", name="Отозвать", exact=True).click()
    expect(dialog.get_by_text("Ссылка отозвана.")).to_be_visible()
    recipient.reload()
    expect(card.get_by_role("alert")).to_contain_text("Ссылка недоступна")
    expect(card.locator("dd")).to_have_count(0)
    print("PASS selected-field public share, isolated anonymous recipient, revocation and mobile layout", flush=True)


def run():
    with httpx.Client(timeout=10, trust_env=False) as client, sync_playwright() as pw:
        email, password = verified_account(client)
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        owner = browser.new_context(locale="ru-RU", viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        guest = browser.new_context(locale="ru-RU", viewport={"width": 360, "height": 800}, reduced_motion="reduce")
        try:
            local_only(owner)
            local_only(guest)
            page = owner.new_page()
            page.set_default_timeout(12000)
            errors = []
            for context in (owner, guest):
                context.on("weberror", lambda error: errors.append(str(error.error)))
            dialog, alias = open_card(page, email, password)
            vault(page, dialog, password)
            phone(page, dialog)
            sharing(page, dialog, guest, alias)
            assert not errors, errors
        finally:
            browser.close()


if __name__ == "__main__":
    run()
