"""Browser and SMTP acceptance against the loopback development Compose project."""
import os
import re
import smtplib
import time
import uuid
from email.message import EmailMessage

import httpx
from loopback import local_only
from playwright.sync_api import sync_playwright,expect


BASE="http://localhost:8080"
SINK="http://localhost:8025/api/v1"
chrome=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
mail="browser-"+uuid.uuid4().hex[:12]+"@private.test"
password="Browser-test-"+uuid.uuid4().hex
errors=[]
def captured(recipient, subject=None):
    with httpx.Client(timeout=5,trust_env=False) as client:
        for i in range(25):
            for m in client.get(SINK+"/messages").json()["messages"]:
                if any(x["Address"]==recipient for x in m["To"]) and (not subject or subject in m["Subject"]):
                    return client.get(SINK+"/message/"+m["ID"]).json()
            time.sleep(.45)
    raise RuntimeError("Mailpit did not receive expected local message")
def info(label): print(label,flush=True)
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=chrome)
    ctx=browser.new_context(viewport={"width":1366,"height":920},locale="ru-RU",reduced_motion="reduce")
    local_only(ctx)
    page=ctx.new_page()
    page.set_default_timeout(12000)
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.goto(BASE)
    page.get_by_role("link",name="Войти",exact=True).click()
    page.get_by_role("link",name="Посмотреть демо").click()
    page.get_by_role("navigation", name="Кабинет").get_by_role("link",name="Сайты").click()
    expect(page.get_by_role("button",name="Открыть контакт Ozon")).to_be_visible()
    page.get_by_role("button",name="Добавить сайт",exact=True).first.click()
    page.get_by_label("Название",exact=True).fill("Учебный магазин")
    page.get_by_role("dialog").get_by_role("button",name="Создать карточку",exact=True).click()
    page.get_by_role("dialog").get_by_role("button",name="Почта",exact=True).click()
    expect(page.locator("dialog .address-box code")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button",name="Открыть контакт Учебный магазин")).to_be_visible()
    page.keyboard.press("/")
    expect(page.locator("#search")).to_be_focused()
    page.locator("#search").blur()
    page.keyboard.press("Control+k")
    page.get_by_label("Запрос для поиска").fill("учебный")
    expect(page.get_by_role("dialog").get_by_role("button",name=re.compile("Учебный магазин"))).to_have_count(1)
    page.keyboard.press("Escape")
    page.set_viewport_size({"width":360,"height":800})
    page.evaluate("window.scrollTo(0,0)")
    assert page.evaluate("document.documentElement.scrollWidth") == 360
    page.get_by_role("button",name="Открыть меню").click()
    page.locator(".ds-door").get_by_role("link",name="Все сайты",exact=True).click()
    expect(page.get_by_role("heading",name=re.compile("^Все сайты"))).to_be_visible()
    page.get_by_role("button",name="Открыть контакт Учебный магазин").click()
    page.get_by_role("dialog").get_by_role("button",name="Почта",exact=True).click()
    page.locator("dialog summary").filter(has_text="Настройки связи").click()
    page.get_by_role("checkbox",name=re.compile("Принимать письма")).uncheck()
    expect(page.get_by_role("dialog").get_by_text("Отключён",exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    page.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText:async()=>{throw Error('denied')}}})")
    page.get_by_role("button",name="Скопировать адрес Учебный магазин").click()
    expect(page.get_by_role("dialog").get_by_label("Адрес для копирования")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("navigation", name="Быстрые действия").get_by_role("link",name="Обзор").click()
    expect(page).to_have_url(re.compile("#demo/home$"))
    info("PASS mobile 360, create, search, disable, clipboard fallback")
    page.set_viewport_size({"width":1280,"height":900})
    page.get_by_role("button",name=re.compile("Демо-профиль")).click()
    page.get_by_role("dialog").get_by_role("link",name="Войти в аккаунт").click()
    dlg=page.locator(".auth")
    dlg.get_by_role("button",name="Создать аккаунт").click()
    dlg.get_by_label("Электронная почта").fill(mail)
    dlg.get_by_label("Пароль",exact=True).fill(password)
    dlg.get_by_role("checkbox").check()
    dlg.get_by_role("button",name="Создать аккаунт").click()
    expect(dlg.get_by_text(re.compile("Проверьте почту и подтвердите"))).to_be_visible()
    letter=captured(mail)
    # Verification token never enters script output.
    link=re.search(r"http://localhost:8080/\?action=verify-email#token=[A-Za-z0-9_-]+",letter["Text"])[0]
    page.goto(link)
    dlg.get_by_role("button",name="Подтвердить",exact=True).click()
    expect(dlg.get_by_text("Почтовый адрес подтверждён.")).to_be_visible()
    dlg.get_by_role("button",name="Перейти ко входу").click()
    dlg.get_by_label("Электронная почта").fill(mail)
    dlg.get_by_label("Пароль",exact=True).fill(password)
    dlg.get_by_role("button",name="Войти",exact=True).click()
    expect(dlg).to_have_count(0)
    dlg=page.get_by_role("dialog")
    profile=page.get_by_role("button",name="Профиль и настройки")
    profile.click()
    expect(dlg.get_by_text(re.compile("Free"))).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button",name="Открыть контакт Ozon")).to_have_count(0)
    info("PASS registration, Mailpit verification, login, clean owner workspace")
    page.get_by_role("button",name="Добавить сайт",exact=True).first.click()
    dlg.get_by_label("Название",exact=True).fill("Проверка почты")
    dlg.get_by_role("button",name="Создать маску",exact=True).click()
    alias=dlg.locator(".address-box code").inner_text()
    page.keyboard.press("Escape")
    sender="shop-"+uuid.uuid4().hex[:9]+"@bookshop.test"
    wire=EmailMessage()
    wire["From"]=sender
    wire["To"]=alias
    wire["Subject"]="Заказ для браузерной проверки"
    wire.set_content("Добрый день! Когда вам будет удобно забрать заказ?")
    with smtplib.SMTP("127.0.0.1",2525,timeout=8) as smtp:
        smtp.send_message(wire)
    page.get_by_role("navigation", name="Кабинет").get_by_role("link",name=re.compile("^Входящие")).click()
    for i in range(16):
        page.get_by_role("button",name="Обновить").click()
        if page.get_by_text(wire["Subject"],exact=True).count(): break
        page.wait_for_timeout(450)
    page.get_by_text(wire["Subject"],exact=True).click()
    dlg=page.locator(".message-pane")
    dlg.get_by_role("button",name="Ответить",exact=True).click()
    dlg.get_by_label("Ваш ответ").fill("Заберу сегодня.")
    dlg.get_by_role("button",name="Предпросмотр").click()
    dlg.get_by_role("button",name="Отправить",exact=True).click()
    expect(dlg.get_by_text("Заберу сегодня.",exact=True)).to_be_visible()
    reply=captured(sender)
    assert reply["From"]["Address"]==alias and mail not in str(reply["From"]) and reply["Text"].strip()=="Заберу сегодня."
    page.keyboard.press("Escape")
    page.get_by_role("button",name="Исходящие",exact=True).click()
    expect(page.locator(".message-row").get_by_text("Ваш ответ",exact=True)).to_be_visible()
    page.get_by_role("navigation", name="Кабинет").get_by_role("link",name="Сайты",exact=True).click()
    page.get_by_role("button",name="Открыть контакт Проверка почты").click()
    dlg=page.get_by_role("dialog")
    dlg.locator("summary").filter(has_text="Настройки связи").click()
    dlg.get_by_role("checkbox",name=re.compile("Принимать письма")).click()
    expect(dlg.locator("summary").get_by_text("Отключён",exact=True)).to_be_visible()
    with smtplib.SMTP("127.0.0.1",2525,timeout=8) as smtp:
        try: smtp.send_message(wire)
        except smtplib.SMTPRecipientsRefused as refused: assert refused.recipients[alias][0]==550
        else: raise AssertionError("disabled address accepted")
    page.keyboard.press("Escape")
    assert not errors,errors
    info("PASS browser create -> SMTP receive -> browser reply -> Mailpit, outbound list, disable -> 550")
    profile.click()
    dlg.get_by_role("link",name="Тариф и лимиты",exact=True).click()
    expect(page.get_by_text("Заказов пока нет.")).to_be_visible()
    profile.click()
    dlg.get_by_role("link",name="Настройки",exact=True).click()
    page.get_by_role("button",name="Данные",exact=True).click()
    page.get_by_role("button",name="Экспортировать",exact=True).click()
    dlg.get_by_label("Подтвердите пароль").fill(password)
    with page.expect_download() as downloading:
        dlg.get_by_role("button",name="Подтвердить",exact=True).click()
    assert downloading.value.suggested_filename=="twin-export.zip"
    dlg.get_by_role("button",name="Готово",exact=True).click()
    page.get_by_role("button",name="Выйти из аккаунта",exact=True).click()
    expect(page.get_by_role("link",name="Открыть демо",exact=True)).to_be_visible()
    info("PASS plans, protected ZIP export, logout")
    page.goto(BASE+"/admin")
    expect(page.get_by_role("heading",name="Служебный кабинет")).to_be_visible()
    info("PASS separate admin login")
    browser.close()
