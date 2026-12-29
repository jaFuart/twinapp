"""Calendar on a disposable Android 15 emulator, local HTTPS gateway and web cabinet.

Run with --wifi to pair a clean emulator or --paired to check an in-place upgrade.
The test uses synthetic accounts and a loopback-only browser. No real subscriptions.
"""
import argparse
import json
import os
from http.cookiejar import CookieJar
from pathlib import Path
import re
import sys
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from playwright.sync_api import expect, sync_playwright

from local_mail import APP, ORIGIN, configure_wifi, new_account, post_json, wifi_target
from local_notifications import foreground
from local_orders import OrdersPhone
from local_parking import visible, wait_for

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web" / "tests"))
from loopback import local_only


def edit_online(email, password, name, amount, replacement):
    assert ORIGIN == "http://localhost:8080"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        ctx = browser.new_context(locale="ru-RU", reduced_motion="reduce")
        local_only(ctx)
        try:
            assert ctx.request.post(ORIGIN + "/api/v1/auth/login", headers={"Origin": ORIGIN},
                                    data={"email": email, "password": password}).ok
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(ORIGIN + "/#app/pay")
            expect(page.locator(".twin-calendar strong")).to_contain_text(amount)
            page.locator(".dash-row").filter(has_text=name).first.click()
            panel = page.get_by_role("dialog")
            panel.locator('[name="amount"]').fill(replacement)
            panel.get_by_role("button", name="Сохранить", exact=True).click()
            expect(panel).to_have_count(0)
            expect(page.locator(".twin-calendar strong")).to_contain_text(replacement)
        finally:
            ctx.close()
            browser.close()


def hide_keyboard(p):
    if "mImeShowing=true" in p.run("shell", "dumpsys", "window"):
        p.run("shell", "input", "keyevent", "KEYCODE_BACK")


def fill(p, hint, value):
    # Focus and IME movement can scroll the next field, so always locate it again.
    for _ in range(5):
        nodes = p.nodes()
        target = next((n for n in nodes if n.get("class") == "android.widget.EditText"
                       and n.get("text") == hint), None)
        if target is not None:
            left, top, right, bottom = map(int, re.findall(r"\d+", target.get("bounds")))
            if bottom - top >= 75:
                p.tap(target.attrib)
                p.run("shell", "input", "text", value)
                hide_keyboard(p)
                p.find(lambda n: n["class"] == "android.widget.EditText" and n["text"] == value, "filled field")
                return
        p.run("shell", "input", "swipe", "420", "1250", "420", "860", "400")
    raise AssertionError("Missing input " + hint)


def has_reminder(p):
    return f"|{APP}|121|" in p.run("shell", "cmd", "notification", "list")


def enable_reminders(p):
    p.choose("Включить напоминания", scroll=True, exact=True)
    for _ in range(10):
        nodes = p.nodes()
        allow = next((n for n in nodes if n.get("resource-id", "").endswith(":id/permission_allow_button")), None)
        if allow is not None:
            p.tap(allow.attrib)
        if has_reminder(p):
            break
        time.sleep(.2)
    assert has_reminder(p)
    p.run("shell", "cmd", "statusbar", "expand-notifications")
    p.find(lambda n: "Твин · Подписки" in n["text"], "private calendar notification")
    text = " ".join(n.get("text", "") for n in p.nodes() if n.get("package") == "com.android.systemui")
    assert "299" not in text and "CinemaTest" not in text and "MaskMock" not in text and "8123" not in text
    p.click("Твин · Подписки")
    wait_for(lambda: not has_reminder(p), 12)
    visible(p, "Подписки")
    p.choose("Обновить календарь", scroll=True)
    p.locate("Выключить напоминания", scroll=True)
    assert not has_reminder(p), "Already viewed reminder returned after refresh"
    print("PASS opt-in, private notification, deep link and duplicate suppression", flush=True)


def check(p):
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    csrf = post_json(http, "auth/login", {"email": email, "password": password})["csrf_token"]
    card = post_json(http, "identities", {"label": "MaskMock", "site_host": "calendar.example.test"}, csrf)

    def rows():
        with http.open(ORIGIN + "/api/v1/me/reminders", timeout=10) as response:
            return json.load(response)["items"]

    visible(p, "Вход в Твин")
    p.input_fields([email, password])
    hide_keyboard(p)
    p.click("Войти")
    p.click("Подписки")
    p.click("Добавить подписку")
    visible(p, "Новая подписка")
    fill(p, "Например, онлайн-кинотеатр", "CinemaTest")
    fill(p, "299,90", "299.90")
    p.choose("Каждый месяц", scroll=True, exact=True)
    p.choose("Раз в квартал", exact=True)
    p.choose("Раз в квартал", scroll=True, exact=True)
    p.choose("Каждый месяц", exact=True)
    p.choose("Привязать маску", scroll=True)
    p.choose("MaskMock")
    p.locate("MaskMock", scroll=True)
    p.choose("Указать карту", scroll=True)
    fill(p, "Например, основная", "Main")
    fill(p, "0000", "8123")
    p.choose("Сохранить", scroll=True, exact=True)
    wait_for(lambda: len(rows()) == 1, 10)
    saved, = rows()
    assert saved["name"] == "CinemaTest" and saved["identity_id"] == card["id"]
    assert saved["amount_minor"] == 29990 and saved["notice_days"] == 3 and saved["interval"] == "month"
    assert saved["card_name"] == "Main" and saved["last4"] == "8123" and saved["active"]
    p.locate("299,90")
    p.click("Следующий месяц")
    visible(p, "Текущий месяц")
    p.locate("299,90")
    p.click("Текущий месяц")
    p.locate("299,90")
    assert not has_reminder(p)
    print("PASS create, kopecks, mask, last four digits, period and month navigation with no default alerts", flush=True)

    enable_reminders(p)
    p.click("Назад")
    p.click("Подписки")
    p.choose("CinemaTest", scroll=True)
    visible(p, "Изменить подписку")
    edit_online(email, password, "CinemaTest", "299,90", "550")
    p.choose("Сохранить", scroll=True, exact=True)
    visible(p, "Календарь изменился")
    p.choose("Загрузить", exact=True)
    p.locate("550")
    online, = rows()
    assert online["amount_minor"] == 55000 and online["version"] == 2
    assert online["last4"] == "8123" and online["identity_id"] == card["id"]
    print("PASS actual cabinet edits the Android entry, stale Android edit refused and latest version reloaded", flush=True)

    def toggle():
        p.choose("CinemaTest", scroll=True)
        visible(p, "Изменить подписку")
        p.choose("Учитывать в календаре", scroll=True)
        p.choose("Сохранить", scroll=True, exact=True)

    toggle()
    wait_for(lambda: not rows()[0]["active"], 10)
    p.locate("0\u00a0₽")
    p.click("Все подписки")
    p.locate("На паузе", scroll=True)
    toggle()
    wait_for(lambda: rows()[0]["active"], 10)
    p.locate("550")
    wait_for(lambda: has_reminder(p), 12)
    p.choose("CinemaTest", scroll=True)
    p.choose("Удалить запись", scroll=True)
    visible(p, "Удалить запись?")
    p.choose("Удалить", exact=True)
    wait_for(lambda: not rows(), 12)
    wait_for(lambda: not has_reminder(p), 12)
    print("PASS pause, resume, delete, remove stale notification and clear the web calendar", flush=True)
    p.choose("Выключить напоминания", scroll=True)
    p.locate("Включить напоминания", scroll=True)
    p.click("Назад")
    p.click("Выйти")
    visible(p, "Вход в Твин")
    assert not has_reminder(p)
    print("PASS opt-out and logout", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--paired", action="store_true")
    modes.add_argument("--wifi", type=wifi_target)
    args = parser.parse_args()
    p = OrdersPhone(args.adb, args.serial)
    if args.wifi:
        p.run("shell", "pm", "clear", APP)
        configure_wifi(p, args.wifi)
    else:
        foreground(p)
        visible(p, "Вход в Твин")
        p.locate("https://10.0.2.2:")
    check(p)


if __name__ == "__main__":
    main()
