"""Verify Android 15 notification actions on a disposable emulator over pinned Wi-Fi.

This test resets the installed app's local data on the specified emulator.
Start the browser-demo profile and Wi-Fi gateway, then install the APK. Run with
--serial emulator-PORT --wifi 'https://IP:PORT#FINGERPRINT'. All mail and account
data belong to a freshly created local fixture. Add --job to exercise Android's
periodic fallback after the user stops the foreground service from the OS.
"""
import argparse
from email.message import EmailMessage
from email.utils import make_msgid
from http.cookiejar import CookieJar
import json
import re
import secrets
import shlex
import smtplib
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_mail import APP, ORIGIN, TITLE, Phone, new_account, post_json, shop_form, wifi_target


COPY = "Скопировать код"
ENABLE = "Включить уведомления"
DISABLE = "Выключить уведомления"


def send_mail(alias, subject, body):
    msg = EmailMessage()
    msg["From"] = "orders@bookshop.test"
    msg["To"] = alias
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="bookshop.test")
    msg.set_content(body)
    with smtplib.SMTP("127.0.0.1", 2525, timeout=8, local_hostname="bookshop.test") as smtp:
        smtp.send_message(msg)


def delivered(http, card, subject):
    query = urlencode({"identity_id": card["id"], "inbox_summary": "true"})
    end = time.monotonic() + 40
    while time.monotonic() < end:
        with http.open(ORIGIN + "/api/v1/messages?" + query, timeout=6) as response:
            for mail in json.load(response)["items"]:
                if mail["subject"] == subject:
                    return mail
        time.sleep(0.5)
    raise AssertionError("The test SMTP message did not reach the local inbox")


def mail_keys(phone):
    return [key for key in phone.run("shell", "cmd", "notification", "list").splitlines()
            if f"|{APP}|2|mail:" in key]


def wait_key(phone, mail):
    end = time.monotonic() + 65
    wanted = "|mail:" + mail["id"] + "|"
    while time.monotonic() < end:
        matches = [key for key in mail_keys(phone) if wanted in key]
        if matches:
            assert len(matches) == 1
            return matches[0]
        time.sleep(0.6)
    raise AssertionError("No system notification for the new inbox message")


def show_copy_action(phone):
    phone.run("shell", "cmd", "statusbar", "expand-notifications")
    end = time.monotonic() + 25
    expanded = set()
    while time.monotonic() < end:
        nodes = phone.nodes()
        for node in nodes:
            if node.get("text", "").casefold() == COPY.casefold():
                assert node.get("package") == "com.android.systemui", "Expected an action in the system shade"
                phone.tap(node.attrib)
                return
        # SystemUI may wrap the letter and foreground-service status in a
        # collapsed group. Expand the group, then the nested letter if needed.
        for node in reversed(nodes):
            descendants = list(node.iter("node"))
            if not any(TITLE in item.get("text", "") for item in descendants):
                continue
            icon = next((item for item in descendants
                         if item.get("resource-id", "").endswith("/expand_button")
                         and item.get("bounds") not in expanded
                         and item.get("content-desc", "").casefold() not in ("collapse", "свернуть")), None)
            if icon is not None:
                expanded.add(icon.get("bounds"))
                phone.tap(icon.attrib)
                break
        time.sleep(0.25)
    raise AssertionError("The system notification did not offer to copy the code")


def enable(phone, expect_prompt=False):
    phone.click(ENABLE)
    granted = False
    for _ in range(7):
        nodes = phone.nodes()
        if any(n.get("text") == DISABLE and n.get("enabled") == "true" for n in nodes):
            assert granted or not expect_prompt, "The Android runtime notification permission was never requested"
            return
        grant = next((n for n in nodes if n.get("resource-id", "").endswith(":id/permission_allow_button")), None)
        if grant is not None:
            phone.tap(grant.attrib)
            granted = True
        time.sleep(0.4)
    raise AssertionError("Could not enable Android mail notifications")


def foreground(phone):
    phone.run("shell", "cmd", "statusbar", "collapse")
    phone.run("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")


def assert_silent_delivery(phone, http, card, subject):
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    send_mail(card["email_alias"]["address"], subject, "Новое письмо без кода.")
    delivered(http, card, subject)
    end = time.monotonic() + 12
    while time.monotonic() < end:
        assert not mail_keys(phone), "Notifications remained active"
        time.sleep(1)


def check_wifi_reconnect(phone, http, card, wifi):
    host = urlsplit(wifi).hostname
    assert "dev wlan0" in phone.run("shell", "ip", "route", "get", host)
    assert "Wifi is enabled" in phone.run("shell", "cmd", "wifi", "status")
    mobile = phone.run("shell", "settings", "get", "global", "mobile_data").strip()
    assert mobile in ("0", "1"), "Could not determine whether mobile data is enabled"
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    try:
        if mobile == "1":
            phone.run("shell", "svc", "data", "disable")
        phone.run("shell", "svc", "wifi", "disable")
        end = time.monotonic() + 20
        while "Active default network: none" not in phone.run("shell", "dumpsys", "connectivity"):
            assert time.monotonic() < end, "The emulator still has another network connection"
            time.sleep(0.5)
        send_mail(card["email_alias"]["address"], "Без сети", "Письмо отправили, пока телефон без Wi-Fi.")
        stored = delivered(http, card, "Без сети")
        end = time.monotonic() + 11
        while time.monotonic() < end:
            assert not any("|mail:" + stored["id"] + "|" in item for item in mail_keys(phone))
            time.sleep(1)
    finally:
        try:
            phone.run("shell", "svc", "wifi", "enable")
            end = time.monotonic() + 25
            while "Active default network: none" in phone.run("shell", "dumpsys", "connectivity"):
                assert time.monotonic() < end, "Wi-Fi did not reconnect"
                time.sleep(0.5)
            assert "dev wlan0" in phone.run("shell", "ip", "route", "get", host)
        finally:
            if mobile == "1":
                phone.run("shell", "svc", "data", "enable")
    wait_key(phone, stored)
    print("PASS queued SMTP mail appeared after Wi-Fi returned, while the app stayed on Home", flush=True)


def run(adb, serial, wifi, check_job):
    phone = Phone(adb, serial)
    assert not phone.run("reverse", "--list").strip(), "The Wi-Fi test requires no reverse tunnels"
    phone.run("shell", "cmd", "statusbar", "collapse")
    assert "Success" in phone.run("shell", "pm", "clear", APP), "Could not reset the disposable Android fixture"
    link = "ukrytie://connect?url=" + quote(wifi, safe="")
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", link, "-p", APP)
    phone.click("Подключиться по Wi-Fi")
    phone.find(lambda n: n["text"] == "Вход в Укрытие", "login")

    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    csrf = post_json(http, "auth/login", {"email": email, "password": password})["csrf_token"]
    card = post_json(http, "identities", {"label": "AndroidNotify" + secrets.token_hex(3),
                                          "site_host": "shop.localhost"}, csrf)
    alias = card["email_alias"]["address"]
    send_mail(alias, "До включения", "Архивное письмо.")
    old = delivered(http, card, "До включения")
    phone.input_fields([email, password])
    phone.click("Войти")
    enable(phone, expect_prompt=True)
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")

    assert "Письмо отправлено" in shop_form(http, "/register", {"email": alias})
    fresh = delivered(http, card, TITLE)
    key = wait_key(phone, fresh)
    assert not any("|mail:" + old["id"] + "|" in item for item in mail_keys(phone))
    record = phone.run("shell", "cmd", "notification", "get", shlex.quote(key))
    assert COPY in record and "incoming_mail" in record
    show_copy_action(phone)
    tasks = phone.run("shell", "dumpsys", "activity", "activities")
    resumed = [line for line in tasks.splitlines() if "topResumedActivity=" in line]
    assert resumed and all(APP not in line for line in resumed), "Copy opened the app"
    foreground(phone)
    phone.find(lambda n: n["text"] == "Карточки", "notification action left the inbox closed")
    phone.click("Создать адрес")
    field = phone.find(lambda n: n["class"] == "android.widget.EditText", "blank draft")
    phone.tap(field)
    phone.run("shell", "input", "keyevent", "KEYCODE_PASTE")
    pasted = phone.find(lambda n: n["class"] == "android.widget.EditText" and re.fullmatch(r"[0-9]{6}", n["text"]),
                        "code from Android clipboard")
    assert "Регистрация подтверждена" in shop_form(http, "/confirm", {"code": pasted["text"]})
    assert not delivered(http, card, TITLE)["read"], "A notification must leave the message unread"
    print("PASS background Wi-Fi delivery, copy directly from Android notification, shop accepted the pasted code",
          flush=True)

    phone.click("Назад")
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    if check_job:
        # Android's active-apps Stop removes the process but keeps scheduled jobs.
        phone.run("shell", "cmd", "activity", "stop-app", APP)
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if not any(row.split()[-1:] == [APP] for row in phone.run("shell", "ps", "-A").splitlines()):
                break
            time.sleep(0.3)
        else:
            raise AssertionError("Foreground listener survived Android's Stop")
    send_mail(alias, "Два варианта", "Код подтверждения: 112233 или 445566")
    generic = delivered(http, card, "Два варианта")
    if check_job:
        assert not mail_keys(phone), "The foreground listener was still checking mail"
        result = phone.run("shell", "cmd", "jobscheduler", "run", "-f", APP, str(0x554b01))
        assert "Running job" in result, "The OS did not schedule the fallback job"
    key = wait_key(phone, generic)
    record = phone.run("shell", "cmd", "notification", "get", shlex.quote(key))
    assert "incoming_mail" in record and COPY not in record
    if check_job:
        send_mail(alias, "После перезапуска", "Новое письмо без кода.")
        pending = delivered(http, card, "После перезапуска")
    foreground(phone)
    if check_job:
        phone.find(lambda n: n["text"] == "Вход в Укрытие", "fresh login after process restart")
        phone.input_fields([email, password])
        phone.click("Войти")
        phone.find(lambda n: n["text"] == DISABLE and n["enabled"] == "true", "same account restored alerts")
        restored = wait_key(phone, pending)
        assert COPY not in phone.run("shell", "cmd", "notification", "get", shlex.quote(restored))
        assert not any("|mail:" + old["id"] + "|" in item for item in mail_keys(phone))
        print("PASS Android JobScheduler delivered with app stopped, same-account login received queued mail",
              flush=True)
        check_wifi_reconnect(phone, http, card, wifi)
        foreground(phone)
    phone.click(DISABLE)
    phone.find(lambda n: n["text"] == ENABLE, "notifications stopped")
    assert not mail_keys(phone), "Old actions survived disable"
    assert_silent_delivery(phone, http, card, "После отключения")
    foreground(phone)
    enable(phone)
    phone.click("Выйти")
    phone.find(lambda n: n["text"] == "Вход в Укрытие", "signed out")
    assert_silent_delivery(phone, http, card, "После выхода")
    assert not mail_keys(phone) and not phone.run("reverse", "--list").strip()
    print("PASS no old-mail alert, no copy action for ambiguous mail, disable cleared alerts, logout")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", type=wifi_target, required=True)
    cli.add_argument("--job", action="store_true", help="Exercise JobScheduler and re-login after process death")
    args = cli.parse_args()
    run(args.adb, args.serial, args.wifi, args.job)
