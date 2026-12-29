"""Exercise parking on a disposable Android 15 emulator with the loopback Wi-Fi gateway.

Use --paired at the login screen after an APK upgrade, or --wifi to initialize the
test emulator (clears only that emulator's Twin data). No messages leave the fixture.
"""
import argparse
import json
import re
import secrets
import time
from http.cookiejar import CookieJar
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_mail import APP, ORIGIN, Phone, configure_wifi, new_account, post_json, wifi_target
from local_notifications import foreground, enable as enable_mail

PUBLIC = "parking/guest/"


def keys(phone):
    return [k for k in phone.run("shell", "cmd", "notification","list").splitlines() if f"|{APP}|102|park:" in k]


def wait_for(predicate, seconds=38):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.45)
    raise AssertionError("Parking condition timed out")


def visible(phone,label):
    return phone.find(lambda n:n["text"]==label,label)


def tap_scrolling(phone, label):
    for _ in range(4):
        nodes = phone.nodes()
        item = next((n for n in nodes if n.get("text")==label and n.get("enabled")=="true"),None)
        if item is not None:
            x1,y1,x2,y2 = map(int,re.findall(r"\d+",item.get("bounds")))
            if y2-y1 >= 35:
                phone.tap(item.attrib)
                return
        area = next((n for n in nodes if n.get("scrollable")=="true" and n.get("package")==APP), None)
        if area is not None:
            x1,y1,x2,y2 = map(int,re.findall(r"\d+",area.get("bounds")))
            phone.run("shell","input","swipe",str(x2//2),str(y2-90),str(x2//2),str(y1+220),"430")
        else:
            time.sleep(.45)
    phone.click(label)


def enable(phone):
    tap_scrolling(phone, "Включить сигналы")
    for _ in range(10):
        nodes = phone.nodes()
        if any(n.get("text") == "Выключить сигналы" for n in nodes):
            return
        allow = next((n for n in nodes if n.get("resource-id","").endswith(":id/permission_allow_button")),None)
        if allow is not None:
            phone.tap(allow.attrib)
        time.sleep(.3)
    raise AssertionError("Parking notifications not enabled")


def check_diagnostics(phone, *, live=True, probe=False):
    tap_scrolling(phone, "Проверить уведомления")
    visible(phone, "Проверка уведомлений")
    body = phone.find(lambda n: "Сервер доступен." in n["text"], "parking server check")["text"]
    assert "периодическая проверка без push" in body
    assert ("QR-код активен." if live else "QR-код отключён.") in body
    label = "Проба" if probe else "Закрыть"
    phone.tap(phone.find(lambda n: n["text"].casefold() == label.casefold(), label))
    if probe:
        wait_for(lambda: f"|{APP}|104|" in phone.run("shell", "cmd", "notification", "list"), 10)
        assert not keys(phone), "Local diagnostics created a real parking notification"
        assert "Сигналов пока нет" in [n.get("text") for n in phone.nodes()]
        print("PASS server status, local notification in its own slot, no false parking signal", flush=True)


def check_disabled(phone):
    tap_scrolling(phone, "Проверить уведомления")
    visible(phone, "Проверка уведомлений")
    message = phone.find(lambda n: "Сигналы выключены." in n["text"], "unsubscribed device")["text"]
    if "Android блокирует" in message:
        assert not any(n.get("text", "").casefold() == "проба" for n in phone.nodes())
    phone.tap(phone.find(lambda n: n["text"].casefold() == "закрыть", "close diagnostics"))
    assert f"|{APP}|104|" not in phone.run("shell", "cmd", "notification", "list")
    visible(phone, "Включить сигналы")
    print("PASS checking a disabled phone does not enable signals or send a notification", flush=True)


def notification_action(phone, reason, label):
    phone.run("shell","cmd","statusbar","expand-notifications")
    expanded = set()
    for _ in range(10):
        nodes = phone.nodes()
        for item in nodes:
            if item.get("text","").casefold() == label.casefold():
                assert item.get("package") == "com.android.systemui"
                phone.tap(item.attrib)
                return
        for parent in reversed(nodes):
            children = list(parent.iter("node"))
            if not any(reason in child.get("text","") or "Твин · Парковка" in child.get("text","") for child in children):
                continue
            icon = next((item for item in children if item.get("resource-id","").endswith("/expand_button")
                         and item.get("bounds") not in expanded
                         and item.get("content-desc", "").casefold() not in ("collapse", "свернуть")),None)
            if icon is not None:
                expanded.add(icon.get("bounds"))
                phone.tap(icon.attrib)
                break
        time.sleep(.3)
    raise AssertionError("No matching action in SystemUI: " + label)


def direct_reply(phone, guest, ticket, reason, label, index):
    wait_for(lambda: len(keys(phone))==1,65)
    notification_action(phone,reason,label)
    wait_for(lambda: post_json(guest,PUBLIC+"status",ticket).get("answer") == index)
    wait_for(lambda: not keys(phone))
    phone.run("shell","cmd","statusbar","collapse")
    activities = phone.run("shell","dumpsys","activity","activities")
    resumed = [s for s in activities.splitlines() if "mResumedActivity:" in s or "topResumedActivity=" in s]
    assert resumed and all(APP not in s for s in resumed), "Reply opened the app"
    assert post_json(guest,PUBLIC+"close",ticket)["state"]=="closed"


def check(phone):
    http = build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
    guest = build_opener(ProxyHandler({}))
    email,password = new_account(http)
    post_json(http,"auth/login",{"email":email,"password":password})
    def card():
        with http.open(ORIGIN + "/api/v1/parking/card",timeout=10) as response:
            return json.load(response)["card"]

    def ticket(reason):
        body = {"code": urlsplit(link).fragment,"guest":secrets.token_urlsafe(32)}
        assert post_json(guest, PUBLIC+"send",{**body,"reason":reason})["state"] == "sent"
        return body

    visible(phone,"Вход в Твин")
    phone.input_fields([email,password])
    if "mInputShown=true" in phone.run("shell","dumpsys","input_method"):
        phone.run("shell","input","keyevent","KEYCODE_BACK")
    phone.click("Войти")
    phone.click("Парковка")
    phone.click("Создать QR-код")
    visible(phone,"QR-код активен")
    visible(phone,"Сигналов пока нет")
    link = card()["url"]
    assert link.startswith(ORIGIN + "/park#")
    check_disabled(phone)
    enable(phone)
    check_diagnostics(phone, probe=True)
    phone.run("shell","input","keyevent","KEYCODE_HOME")
    first = ticket("blocked")
    direct_reply(phone,guest,first,"Вы перекрыли выезд","Выйду через 3 минуты",0)
    print("PASS create on Android, send as guest and reply directly from the system shade",flush=True)
    foreground(phone)
    phone.click("Назад")
    enable_mail(phone)
    phone.click("Выключить уведомления")
    phone.click("Парковка")
    visible(phone,"Выключить сигналы")
    phone.run("shell","input","keyevent","KEYCODE_HOME")
    data = phone.run("shell","settings","get","global","mobile_data").strip()
    try:
        phone.run("shell","svc","data","disable")
        phone.run("shell","svc","wifi","disable")
        wait_for(lambda:"Active default network: none" in phone.run("shell","dumpsys","connectivity"),22)
        second = ticket("lights")
        time.sleep(11)
        assert not keys(phone)
    finally:
        phone.run("shell","svc","wifi","enable")
        if data == "1":
            phone.run("shell","svc","data","enable")
    direct_reply(phone,guest,second,"У вас горят фары","Погаснут сами",1)
    print("PASS independent mail channel, offline signal, delivery on reconnect and second reply",flush=True)
    foreground(phone)
    visible(phone,"QR-код активен")
    phone.click("QR-код активен")
    visible(phone,"QR-код отключён")
    assert post_json(guest,PUBLIC+"check",{"code":urlsplit(link).fragment}) == {"live":False}
    check_diagnostics(phone, live=False)
    phone.click("QR-код отключён")
    visible(phone,"QR-код активен")
    assert card()["url"]==link
    third = ticket("window")
    wait_for(lambda: bool(keys(phone)),65)
    tap_scrolling(phone,"Спасибо, проверю")
    visible(phone,"Ваш ответ")
    assert post_json(guest,PUBLIC+"status",third)["answer"]==0
    wait_for(lambda:not keys(phone))
    tap_scrolling(phone,"Завершить диалог")
    wait_for(lambda:post_json(guest,PUBLIC+"status",third)["state"]=="closed")
    assert post_json(guest,PUBLIC+"status",third)["state"]=="closed"
    print("PASS pause, resume, in-app reply and close",flush=True)
    phone.click("Назад")
    phone.click("Выйти")
    visible(phone,"Вход в Твин")
    assert not any(f"|{APP}|101|" in k for k in phone.run("shell","cmd","notification","list").splitlines())
    assert not keys(phone)
    print("PASS logout removed the parking subscription from this phone",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial",required=True)
    parser.add_argument("--adb",default="adb")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--wifi",type=wifi_target)
    modes.add_argument("--paired",action="store_true")
    options = parser.parse_args()
    phone = Phone(options.adb,options.serial)
    if options.wifi:
        phone.run("shell","pm","clear",APP)
        configure_wifi(phone,options.wifi)
    else:
        foreground(phone)
        visible(phone,"Вход в Твин")
        assert any(n.get("text","").startswith("https://10.0.2.2:") for n in phone.nodes()), "Expected loopback pairing"
    check(phone)


if __name__ == "__main__":
    main()
