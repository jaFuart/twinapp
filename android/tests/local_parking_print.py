"""Exercise Android 15 (AOSP, English) print, cellular delivery and revoked sessions.

Run on a disposable emulator with Twin installed, the local Wi-Fi gateway and the
Python dependencies listed in web/tests/requirements.txt. Clears the test app only.
"""
import argparse
import json
import secrets
import tempfile
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

import pypdfium2
import zxingcpp

from local_mail import APP, ORIGIN, Phone, new_account, post_json, wifi_target
from local_parking import PUBLIC, direct_reply, enable, keys, tap_scrolling, visible, wait_for


def save_document(phone, printing, *, origin=ORIGIN):
    folder = "/sdcard/Download/"
    def files():
        return {f for f in phone.run("shell", "ls", "-1", folder).splitlines()
                if f.startswith("Twin-Parking") and f.endswith(".pdf")}

    existing = files()
    if printing:
        tap_scrolling(phone, "Печать")
        phone.find(lambda n: n["resource-id"].endswith("/preview_page"), "one-page print preview")
        if not any(n.get("resource-id", "").endswith("/print_button") for n in phone.nodes()):
            phone.click("Select a printer")
            phone.click("Save as PDF")
        phone.click("Save to PDF")
    else:
        tap_scrolling(phone, "Сохранить PDF")
    visible(phone, "Twin-Parking.pdf")
    pickers = {"com.android.documentsui", "com.google.android.documentsui"}
    phone.tap(phone.find(lambda n: n["resource-id"] == "android:id/button1" and
                         n["package"] in pickers and n["enabled"] == "true", "save document"))
    wait_for(lambda: len(files() - existing) == 1)
    name = next(iter(files() - existing))
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp, "card.pdf")
        def complete():
            phone.run("pull", folder + name, str(target))
            return target.read_bytes().strip().endswith(b"%%EOF")
        wait_for(complete)
        return printed_link(target, origin=origin)


def printed_link(target, *, origin=ORIGIN):
    with pypdfium2.PdfDocument(target) as doc:
        assert len(doc) == 1
        page = doc[0]
        assert all(abs(got - want) < 2 for got, want in zip(page.get_size(), (595, 842)))
        artwork = (obj.get_bounds() for obj in page.get_objects() if obj.type == pypdfium2.raw.FPDF_PAGEOBJ_PATH)
        assert any(abs((r-l)*25.4/72 - 110) < .5 and abs((t-b)*25.4/72 - 60) < .5
                   for l,b,r,t in artwork), "Expected a 110 × 60 mm vector card"
        results = []
        for scale, mode in [(1.5, "L"), (3, "RGB")]:
            qr = zxingcpp.read_barcode(page.render(scale=scale).to_pil().convert(mode))
            assert qr and qr.text.startswith(origin + "/park#")
            results.append(qr.text)
        assert results[0] == results[1]
        return results[0]


def check(phone):
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    guest = build_opener(ProxyHandler({}))
    email, password = new_account(http)
    login = post_json(http, "auth/login", {"email": email, "password": password})
    phone.input_fields([email, password])
    if "mInputShown=true" in phone.run("shell", "dumpsys", "input_method"):
        phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
    phone.click("Войти")
    phone.click("Парковка")
    phone.click("Создать QR-код")
    visible(phone, "QR-код активен")
    enable(phone)
    link = save_document(phone, False)
    assert save_document(phone, True) == link
    with http.open(ORIGIN + "/api/v1/parking/card", timeout=10) as response:
        assert json.load(response)["card"]["url"] == link
    print("PASS A4 print adapter and native PDF, matching QR in colour and monochrome", flush=True)

    def signal(reason):
        body = {"code": urlsplit(link).fragment, "guest": secrets.token_urlsafe(32)}
        assert post_json(guest, PUBLIC + "send", {**body, "reason": reason})["state"] == "sent"
        return body

    def cellular():
        networks = phone.run("shell", "dumpsys", "connectivity")
        active = networks.partition("Active default network: ")[2].splitlines()[0].strip()
        return any("NetworkAgentInfo{network{" + active + "}" in row and "MOBILE[" in row and "CONNECTED" in row
                   for row in networks.splitlines())

    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    previous = phone.run("shell", "settings", "get", "global", "mobile_data").strip()
    try:
        phone.run("shell", "svc", "data", "enable")
        phone.run("shell", "svc", "wifi", "disable")
        wait_for(cellular, 30)
        direct_reply(phone, guest, signal("window"), "Открыто окно", "Спасибо, проверю", 0)
        print("PASS printed QR and notification reply on the cellular emulator network", flush=True)
    finally:
        phone.run("shell", "svc", "wifi", "enable")
        if previous == "0":
            phone.run("shell", "svc", "data", "disable")

    wait_for(lambda: "wlan" in phone.run("shell", "ip", "route", "get", "10.0.2.2"), 30)
    phone.run("shell", "am", "stop-app", APP)
    time.sleep(2)

    def run_job():
        result = phone.run("shell", "cmd", "jobscheduler", "run", "-f", APP, str(0x554b02))
        assert "Running job" in result

    body = signal("blocked")
    assert not keys(phone)
    run_job()
    direct_reply(phone, guest, body, "Вы перекрыли выезд", "Уже иду", 1)
    print("PASS system job with foreground service stopped", flush=True)
    signal("lights")
    run_job()
    wait_for(lambda: bool(keys(phone)))
    post_json(http, "auth/logout-all", {}, login["csrf_token"])
    run_job()
    wait_for(lambda: any(f"|{APP}|103|" in k for k in phone.run("shell", "cmd", "notification", "list").splitlines()))
    assert not keys(phone)
    print("PASS revoked session removes signal actions and asks the driver to sign in", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", type=wifi_target, required=True)
    args = cli.parse_args()
    emulator = Phone(args.adb, args.serial)
    emulator.run("shell", "pm", "clear", APP)
    assert not emulator.run("reverse", "--list").strip()
    link = "twinapp://connect?url=" + quote(args.wifi, safe="")
    emulator.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", link, "-p", APP)
    tap_scrolling(emulator, "Подключиться по Wi-Fi")
    visible(emulator, "Вход в Твин")
    check(emulator)
