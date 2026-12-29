"""Exercise encrypted local reminders after process death on a dedicated Android emulator.

Temporarily changes only the test emulator's time zone and networking. No clock changes.
Precondition: Android 15 emulator connected via Wi-Fi to the local twin gateway.
"""
import argparse
from http.cookiejar import CookieJar
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_mail import APP, new_account, post_json, wifi_target
from local_orders import OrdersPhone
from local_parking import visible, wait_for


def zone(offset):
    return "Etc/GMT" if offset == 0 else f"Etc/GMT{-offset:+d}"


def notification(p):
    return f"|{APP}|121|" in p.run("shell", "cmd", "notification", "list")


def test(p, wifi):
    def shell(*args):
        return p.run("shell", *args).strip()

    def change_zone(name):
        shell("cmd", "alarm", "set-timezone", name)
        wait_for(lambda: shell("getprop", "persist.sys.timezone") == name, 12)

    def inactive():
        return APP not in shell("ps", "-A").split()

    host = urlsplit(wifi).hostname
    assert host == "10.0.2.2" and "dev wlan0" in shell("ip", "route", "get", host)
    assert "Wifi is enabled" in shell("cmd", "wifi", "status")
    auto = shell("settings", "get", "global", "auto_time_zone")
    data = shell("settings", "get", "global", "mobile_data")
    old_zone = shell("getprop", "persist.sys.timezone")
    assert auto in ("0", "1") and data in ("0", "1") and old_zone
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    login = post_json(http, "auth/login", {"email": email, "password": password})
    offset = (7 - int(shell("date", "-u", "+%H")) + 12) % 24 - 12
    try:
        assert shell("pm", "clear", APP) == "Success"
        shell("settings", "put", "global", "auto_time_zone", "0")
        change_zone(zone(offset))
        assert shell("date", "+%H") == "07"
        today = shell("date", "+%Y-%m-%d")
        post_json(http, "me/reminders", {"name": "PrivateCinema", "interval": "once", "amount_minor": 42551,
                  "first_date": today, "notice_days": 0, "last4": "8032"}, login["csrf_token"])
        shell("am", "start", "-W", "-a", "android.intent.action.VIEW", "-d",
              "twinapp://connect?url=" + quote(wifi, safe=""), "-p", APP)
        p.choose("Подключиться по Wi-Fi", scroll=True)
        p.login(email, password)
        p.click("Подписки")
        p.locate("425,51")
        p.click("Настройки напоминаний")
        p.choose("Включить напоминания", scroll=True, exact=True)
        for _ in range(10):
            nodes = p.nodes()
            allow = next((n for n in nodes if n.get("resource-id", "").endswith(":id/permission_allow_button")), None)
            if allow is not None:
                p.tap(allow.attrib)
            if any(n.get("text") == "Выключить напоминания" for n in nodes):
                break
        assert "ru.ukrytie.mobile.RENEWAL_ALARM" in shell("dumpsys", "alarm")
        assert not notification(p)
        print("PASS alarm scheduled for later today with no premature notification", flush=True)
        shell("input", "keyevent", "KEYCODE_HOME")
        if data == "1":
            shell("svc", "data", "disable")
        shell("svc", "wifi", "disable")
        wait_for(lambda: "Active default network: none" in shell("dumpsys", "connectivity"), 22)
        shell("am", "kill", APP)
        wait_for(inactive, 20)
        change_zone(zone(offset + 3))
        assert shell("date", "+%Y-%m-%d") == today
        wait_for(lambda: notification(p), 25)
        assert "Active default network: none" in shell("dumpsys", "connectivity")
        print("PASS offline reminder after OS killed the background process and local time crossed 09:00", flush=True)
        shell("cmd", "statusbar", "expand-notifications")
        p.find(lambda n: "Твин · Подписки" in n["text"], "private reminder")
        assert "PrivateCinema" not in " ".join(p.capture())
        p.click("Твин · Подписки")
        visible(p, "Вход в Твин")
        assert "PrivateCinema" not in " ".join(p.capture())
        print("PASS cold tap requests authentication before showing any subscription details", flush=True)
    finally:
        try:
            shell("svc", "wifi", "enable")
            if data == "1":
                shell("svc", "data", "enable")
            wait_for(lambda: "Active default network: none" not in shell("dumpsys", "connectivity"), 30)
        finally:
            try:
                change_zone(old_zone)
            finally:
                shell("settings", "put", "global", "auto_time_zone", auto)

    p.input_fields([email, password])
    if "mImeShowing=true" in shell("dumpsys", "window"):
        p.back()
    p.click("Войти")
    visible(p, "Подписки")
    p.click("Все подписки")
    p.locate("PrivateCinema", scroll=True)
    p.locate("425,51", scroll=True)
    assert not notification(p)
    p.click("Назад")
    p.click("Выйти")
    visible(p, "Вход в Твин")
    assert not notification(p)
    assert not any(n.get("text") == "Выключить напоминания о подписках" for n in p.nodes())
    print("PASS restored network and time zone, deep link after login and cleanup on logout", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", type=wifi_target, required=True)
    cli.add_argument("--disposable-emulator", action="store_true", required=True)
    args = cli.parse_args()
    test(OrdersPhone(args.adb, args.serial), args.wifi)
