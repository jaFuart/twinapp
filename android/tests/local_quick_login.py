"""Verify Keystore sign-in on a disposable Android 15 emulator with no existing PIN.

Use the local TLS test gateway. This test sets a temporary screen lock on the test
emulator, clears only Twin, and removes its own test lock in the cleanup step.
"""
import argparse
import json
import secrets
import time
from http.cookiejar import CookieJar
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

from local_mail import Phone, APP, ORIGIN, new_account, post_json, wifi_target
from local_parking import PUBLIC, direct_reply, enable, tap_scrolling, visible, wait_for
from local_notifications import foreground


def stop(phone):
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    phone.run("shell", "am", "stop-app", APP)
    time.sleep(1)
    assert not phone.run("shell", "pidof", APP, "||", "true").strip()
    foreground(phone)


def enter_device_proof(phone, pin, cancel=False):
    tap_scrolling(phone, "Быстрый вход")
    for _ in range(10):
        nodes = phone.nodes()
        keypad = any(n.get("resource-id", "").endswith(("/pinEntry","/pin_entry","/lockPassword"))
                     or n.get("password") == "true" and n.get("package") == "com.android.systemui" for n in nodes)
        if keypad:
            break
        use_pin = next((n for n in nodes if n.get("package") == "com.android.systemui"
                        and n.get("text", "").casefold() in ("use pin", "использовать пин-код","use screen lock")), None)
        if use_pin is not None:
            phone.tap(use_pin.attrib)
        time.sleep(.4)
    else:
        raise AssertionError("Android did not show the device lock screen")
    if cancel:
        for _ in range(3):
            phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(.6)
            nodes = phone.nodes()
            if not any(n.get("text") == "Быстрый вход в Твин" for n in nodes):
                break
        visible(phone, "Быстрый вход")
        return
    for digit in pin:
        phone.run("shell", "input", "keyevent", "KEYCODE_" + digit)
    phone.run("shell", "input", "keyevent", "KEYCODE_ENTER")


def check(phone, wifi, pin):
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    login = post_json(http, "auth/login", {"email":email, "password":password})
    phone.run("shell", "pm", "clear", APP)
    link = "twinapp://connect?url=" + quote(wifi, safe="")
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", link, "-p", APP)
    tap_scrolling(phone, "Подключиться по Wi-Fi")
    visible(phone, "Вход в Твин")
    phone.input_fields([email, password])
    if "mInputShown=true" in phone.run("shell", "dumpsys", "input_method"):
        phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
    label = "Быстрый вход на 90 дней"
    option = visible(phone, label)
    assert option["checked"] == "false"
    phone.tap(option)
    tap_scrolling(phone, "Войти")
    visible(phone, "Парковка")
    print("PASS opt-in Android Keystore enrollment", flush=True)
    with http.open(ORIGIN+"/api/v1/me/sessions", timeout=10) as response:
        devices = json.load(response)["items"]
    trusted = [d for d in devices if not d["current"] and "быстрый вход" in d["name"]]
    assert len(trusted) == 1
    tap_scrolling(phone, "Парковка")
    phone.click("Создать QR-код")
    visible(phone, "QR-код активен")
    enable(phone)
    with http.open(ORIGIN + "/api/v1/parking/card", timeout=10) as response:
        qr = json.load(response)["card"]["url"]
    assert qr.startswith(ORIGIN + "/park#")
    stop(phone)
    enter_device_proof(phone, pin, True)
    print("PASS cancelling system confirmation kept account locked", flush=True)
    enter_device_proof(phone, pin)
    visible(phone, "Парковка")
    print("PASS cold start and device PIN sign-in without an account password", flush=True)
    tap_scrolling(phone, "Парковка")
    visible(phone, "Выключить сигналы")
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    guest = build_opener(ProxyHandler({}))
    ticket = {"code": urlsplit(qr).fragment, "guest": secrets.token_urlsafe(32)}
    assert post_json(guest, PUBLIC + "send", {**ticket, "reason": "lights"})["state"] == "sent"
    direct_reply(phone, guest, ticket, "У вас горят фары", "Погаснут сами", 1)
    print("PASS same QR and direct notification reply after device PIN sign-in", flush=True)
    stop(phone)
    url = ORIGIN + "/api/v1/me/sessions/" + trusted[0]["id"]
    request = Request(url, method="DELETE", headers={"Origin":ORIGIN,"X-CSRF-Token":login["csrf_token"]})
    with http.open(request,timeout=10) as response:
        assert json.load(response)["revoked"]
    tap_scrolling(phone, "Быстрый вход")
    visible(phone, "Срок быстрого входа истёк или телефон отключён. Войдите по паролю.")
    assert not any(n.get("text") == "Быстрый вход" for n in phone.nodes())
    wait_for(lambda: any(f"|{APP}|103|" in key for key in
                         phone.run("shell", "cmd", "notification", "list").splitlines()), 50)
    print("PASS remote revocation removed quick login and the parking grant", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial",required=True)
    parser.add_argument("--wifi", type=wifi_target,required=True)
    parser.add_argument("--disposable-emulator", action="store_true", required=True)
    args = parser.parse_args()
    emulator = Phone(args.adb, args.serial)
    assert args.wifi.startswith("https://10.0.2.2:")
    assert not emulator.run("reverse","--list").strip()
    test_pin = str(100000 + secrets.randbelow(900000))
    if "CredentialType: NONE" not in emulator.run("shell", "dumpsys", "lock_settings"):
        raise AssertionError("Use a new AOSP emulator with no existing screen lock")
    try:
        emulator.run("shell","locksettings","set-pin",test_pin)
        assert "CredentialType: PIN" in emulator.run("shell", "dumpsys", "lock_settings")
        check(emulator,args.wifi,test_pin)
    finally:
        emulator.run("shell","locksettings","clear","--old",test_pin)
        assert "CredentialType: NONE" in emulator.run("shell", "dumpsys", "lock_settings")
