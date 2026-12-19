"""Exercise the actual local web build with synthetic mail, account, cards and site credentials."""
from email.message import EmailMessage
import hashlib
import os
from pathlib import Path
import re
import smtplib
import time
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright

from chrome_import_ui import API, OLD_SECRET, VAULT_KEY, seed
from chromium_registration import CABINET, verified_account
from iris_ui import button
from loopback import local_only
from vault_fixture import encrypt_box


def screenshot(page, name):
    if output := os.getenv("TWIN_TEST_SHOTS"):
        page.screenshot(path=str(Path(output) / (name + ".png")))


def fits(page, width):
    assert page.evaluate("document.documentElement.scrollWidth") <= width, page.url


def prepare(client):
    email, password = verified_account(client)
    headers, existing = seed(client, email, password)
    client.headers.update(headers)
    contact = client.post(API + "/identities", json={
        "label": "Тестовый магазин", "site_host": "orders.example.test", "note": "Старый текст владельца"
    }).raise_for_status().json()
    path = API + "/identities/" + contact["id"]
    client.patch(path + "/vault", json={"version": 0, "username": "previous-vault-login",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "box": encrypt_box(VAULT_KEY, contact["id"], 1, OLD_SECRET)}).raise_for_status()
    another = client.post(API + "/identities", json={"label":"Архив заказов"}).raise_for_status().json()
    client.patch(API + "/identities/" + another["id"] + "/vault",
                 json={"version":0, "username":"third-login",
                       "box": encrypt_box(VAULT_KEY, another["id"], 1, "weak")}).raise_for_status()
    client.patch(path + "/email-settings", json={"version":1,"screen_senders":True}).raise_for_status()
    line = client.post(path + "/phone-lab").raise_for_status().json()
    for action in ("receive_code","receive_call","miss"):
        line = client.post(path + "/phone-lab/actions",
                           json={"version":line["version"],"action":action}).raise_for_status().json()
    return email, password, contact, path


def send(client, card, title, state, attachment=False):
    mail = EmailMessage()
    mail["Subject"] = title
    mail["From"], mail["To"] = "support@shop.example.test", card["email_alias"]["address"]
    mail.set_content("Код подтверждения: 056217")
    if attachment:
        mail.add_attachment(b"Text for scanner", maintype="text", subtype="plain", filename="Receipt.txt")
    with smtplib.SMTP("127.0.0.1",2525,timeout=12) as smtp:
        smtp.send_message(mail)
    for _ in range(40):
        messages = client.get(API + "/messages").raise_for_status().json()["items"]
        if item := next((m for m in messages if m["subject"] == title), None):
            assert item["state"] == state
            return item
        time.sleep(0.35)
    raise AssertionError("The local SMTP worker did not deliver the test message")


def select(page, view):
    page.goto(CABINET + "/#app/" + view)
    expect(page.locator(".cabinet")).to_be_visible()


def private_checks(page, client, path, password, sent):
    select(page, "watch")
    auth = page.get_by_label("Пароль от Твина")
    key = page.get_by_label("Ключ хранилища", exact=True)
    expect(auth.or_(key)).to_be_visible()
    if auth.is_visible():
        auth.fill(password)
        button(page,"Открыть данные").click()
    key.fill(VAULT_KEY)
    button(page,"Разблокировать").click()
    start = button(page,"Проверить пароли")
    start.click()
    expect(page.get_by_text("Проверено · 3")).to_be_visible()
    expect(page.get_by_text("Используется повторно",exact=True)).to_have_count(2)
    expect(page.get_by_text("Легко угадать",exact=True)).to_have_count(1)
    assert not any("pwnedpasswords" in url for url, _ in sent)
    assert not client.get(path).json()["note"]
    v = client.get(path + "/vault").raise_for_status().json()
    assert v["version"] == 2 and v["fields_box"] and v["login_box"] and not v["username"]
    screenshot(page, "audit")
    calls = []
    digest = hashlib.sha1(OLD_SECRET.encode()).hexdigest().upper()
    def breach(route):
        req = route.request
        calls.append(req.url)
        assert req.headers.get("add-padding") == "true"
        assert not req.headers.get("cookie") and not req.post_data
        suffix = digest[5:]+":2" if req.url.endswith(digest[:5]) else ("F" * 35 + ":0")
        route.fulfill(status=200,body=suffix,headers={"Access-Control-Allow-Origin":"*"})
    page.route("https://api.pwnedpasswords.com/range/*",breach)
    page.get_by_role("checkbox",name=re.compile("Pwned Passwords")).check()
    start.click()
    expect(page.get_by_text(re.compile("Есть в базе утечек"))).to_have_count(2)
    assert len(calls) == 2 and all(re.fullmatch(r"https://api\.pwnedpasswords\.com/range/[0-9A-F]{5}", url) for url in calls)
    page.locator(".twin-audit .dash-row").filter(has_text="Тестовый магазин").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text("Старый текст владельца", exact=True)).to_be_visible()
    expect(dialog.get_by_text("previous-vault-login",exact=True)).to_be_visible()
    button(dialog,"Показать код").click()
    expect(dialog.get_by_label("Одноразовый код сайта",exact=True)).to_have_text(re.compile(r"^\d{6}$"))
    button(dialog,"Изменить данные").click()
    replacement = "Acorn-9/Pluto-Pearl.Violet$2"
    dialog.get_by_label("Новый пароль сайта", exact=True).fill(replacement)
    dialog.get_by_label("Телефон", exact=True).fill("+7 000 555 04 82")
    dialog.get_by_label("Карта · 4 цифры", exact=True).fill("0901")
    dialog.get_by_role("textbox",name="Защищённая заметка", exact=True).fill("Закрытая заметка на устройстве")
    button(dialog,"Добавить поле").click()
    dialog.get_by_label("Название поля", exact=True).fill("Договор")
    dialog.get_by_label("Значение", exact=True).fill("тест-561-915")
    button(dialog,"Сохранить данные").click()
    expect(dialog.get_by_text("Данные для входа сохранены",exact=True)).to_be_visible()
    expect(dialog.get_by_text("тест-561-915",exact=True)).to_be_visible()
    expect(dialog.get_by_text("•••• 0901",exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    assert client.get(path + "/vault").json()["version"] == 3
    assert not any(s in str(sent) for s in (replacement, "Закрытая заметка на устройстве",
         "тест-561-915", "+7 000 555 04 82"))
    expect(page.locator(".twin-audit .dash-row")).to_have_count(0)
    page.get_by_role("checkbox",name=re.compile("Pwned Passwords")).uncheck()
    start.click()
    expect(page.get_by_text("Проверено · 3")).to_be_visible()
    expect(page.locator(".twin-audit .dash-row")).to_have_count(1)
    expect(page.locator(".twin-audit")).not_to_contain_text("Тестовый магазин")
    assert not any(s in str(sent) for s in (VAULT_KEY,OLD_SECRET,"previous-vault-login","Старый текст владельца","JBSWY3DPEHPK3PXP"))
    select(page,"scan")
    expect(page.get_by_text("Личные поля шифруются на устройстве")).to_be_visible()
    expect(page.get_by_text(re.compile("Активные сеансы ·"))).to_be_visible()
    print("PASS private upgrade, local repeated and weak passwords, opt-in mocked breach match and security center")


def calendar(page, client, card):
    select(page,"pay")
    button(page,"Добавить подписку").click()
    panel=page.get_by_role("dialog")
    panel.locator('[name="name"]').fill("Тестовая подписка")
    panel.locator('[name="card"]').select_option(card["id"])
    panel.locator('[name="amount"]').fill("299,49")
    panel.locator('[name="card_name"]').fill("Основная")
    panel.locator('[name="last4"]').fill("0019")
    button(panel,"Сохранить").click()
    expect(panel).to_have_count(0)
    expect(page.locator(".twin-calendar strong")).to_contain_text("299,49")
    row=client.get(API+"/me/reminders").json()["items"][0]
    assert row["identity_id"]==card["id"] and row["amount_minor"]==29949 and row["last4"]=="0019" and row["card_name"]=="Основная"
    button(page,"Следующий месяц").click()
    expect(page.locator(".twin-calendar strong")).to_contain_text("299,49")
    button(page,"Предыдущий месяц").click()
    screenshot(page,"calendar")
    page.locator(".dash-row").filter(has_text="Тестовая подписка").first.click()
    panel.locator('[name="amount"]').fill("550")
    button(panel,"Сохранить").click()
    expect(page.locator(".twin-calendar strong")).to_contain_text("550")
    select(page,"home")
    expect(page.locator(".twin-notice")).to_contain_text("Тестовая подписка")
    print("PASS schedule, kopecks, calendar navigation, editing and reminder")


def timeline(page,client,card,path):
    send(client,card,"Письмо от магазина","request")
    select(page,"inbox")
    page.reload()
    rows=page.locator(".message-row")
    expect(rows.filter(has_text="Письмо от магазина")).to_have_count(0)
    button(page,"События").click()
    expect(rows.filter(has_text="Тестовая подписка")).to_have_count(1)
    expect(rows.filter(has_text="Создана маска")).to_have_count(3)
    button(page,"SMS").click()
    expect(rows).to_have_count(1)
    rows.first.click()
    expect(page.locator(".letter-body")).to_contain_text("Код учебного магазина")
    page.locator(".twin-tabs").get_by_role("button",name="Звонки").click()
    expect(rows.filter(has_text="Пропущенный звонок")).to_have_count(1)
    select(page,"scan")
    page.get_by_role("link",name=re.compile("Запросы от новых отправителей")).click()
    expect(page.locator(".twin-tabs").get_by_role("button",name=re.compile("Запросы"))).to_have_attribute("aria-pressed","true")
    rows.filter(has_text="Письмо от магазина").click()
    expect(page.locator(".twin-decide")).to_be_visible()
    screenshot(page,"request")
    button(page,"Принимать тихо").click()
    expect(page.locator(".twin-decide")).to_have_count(0)
    rule=client.get(path+"/senders").json()["items"][0]
    assert rule["silent"]
    send(client,card,"Повторное письмо","inbox")
    send(client,card,"Непроверенный файл","quarantine",attachment=True)
    page.reload()
    button(page,"Коды").click()
    expect(rows.filter(has_text="Повторное письмо")).to_have_count(1)
    expect(rows.filter(has_text="Непроверенный файл")).to_have_count(0)
    button(page,"Карантин").click()
    rows.filter(has_text="Непроверенный файл").click()
    expect(page.locator(".twin-attachments")).to_have_count(0)
    expect(page.locator(".twin-decide")).to_have_count(0)
    print("PASS real loopback SMTP, request, silent senders, unscanned file isolation, code, SMS, call and event filters")


def run():
    assert CABINET=="http://localhost:8080"
    with httpx.Client(timeout=15,trust_env=False) as client, sync_playwright() as pw:
        email,password,card,path=prepare(client)
        browser=pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        ctx=browser.new_context(locale="ru-RU",viewport={"width":1360,"height":920},reduced_motion="reduce")
        local_only(ctx)
        page=ctx.new_page()
        page.set_default_timeout(10000)
        sent,errors=[],[]
        try:
            assert ctx.request.post(API+"/auth/login",headers={"Origin":CABINET}, data={"email":email,"password":password}).ok
            page.on("pageerror",lambda e: errors.append(type(e).__name__))
            page.on("request",lambda r: sent.append((r.url,r.post_data or "")))
            private_checks(page,client,path,password,sent)
            calendar(page,client,card)
            timeline(page,client,card,path)
            for width in [320,360,768,1280]:
                page.set_viewport_size({"width":width,"height":822})
                for view, selector in [("pay",".twin-calendar"),("inbox",".twin-tabs"),("scan",".dash-row"),("watch",".twin-audit, .vault-area, .vault-unlocked")]:
                    select(page,view)
                    expect(page.locator(selector).first).to_be_visible()
                    fits(page,width)
                    if width==360: screenshot(page,view+"-mobile")
            select(page,"pay")
            page.locator(".dash-row").filter(has_text="Тестовая подписка").first.click()
            panel=page.get_by_role("dialog")
            button(panel,"Удалить запись").click()
            button(panel,"Подтвердить удаление").click()
            expect(panel).to_have_count(0)
            assert not client.get(API+"/me/reminders").json()["items"]
            assert not errors,errors
            print("PASS layout at 320, 360, 768 and 1280px, subscription deletion")
        except Exception:
            screenshot(page,"workspace-failure")
            raise
        finally:
            ctx.close()
            browser.close()


if __name__=="__main__":
    run()
