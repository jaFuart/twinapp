"""Exercise the installed app on a disposable Android emulator against local Compose.

Run with the browser-demo profile, adb on PATH and --serial emulator-PORT.
For transport over Wi-Fi, supply the desktop's --wifi 'https://IP:PORT#FINGERPRINT'.
ADB drives the emulator UI; the Wi-Fi scenario requires an empty reverse-tunnel list.
The test creates a new local account and alias. It uses no existing credentials.
"""
import argparse
import base64
import hmac
import ipaddress
from http.cookiejar import CookieJar
import json
import re
import secrets
import subprocess
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request


ORIGIN = "http://localhost:8080"
MAILPIT = "http://localhost:8025/api/v1"
SHOP = "http://shop.localhost:8091"
SHOP_ENDPOINT = "http://127.0.0.1:8091"
TITLE = "Регистрация в учебном магазине"
APP = "ru.ukrytie.mobile"


def post_json(http, path, body, csrf=None):
    headers = {"Origin": ORIGIN, "Content-Type": "application/json"}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    with http.open(Request(ORIGIN + "/api/v1/" + path, json.dumps(body).encode(), headers), timeout=10) as response:
        return json.load(response)


def new_account(http):
    email = "android-" + secrets.token_hex(7) + "@private.test"
    password = "Local" + secrets.token_hex(14)

    post_json(http, "auth/register", {"email": email, "password": password, "adult_consent": True})
    for _ in range(35):
        with http.open(MAILPIT + "/search?" + urlencode({"query": "to:" + email}), timeout=8) as response:
            unread = json.load(response)["messages"]
        for item in unread:
            if not any(recipient["Address"] == email for recipient in item["To"]):
                continue
            with http.open(MAILPIT + "/message/" + item["ID"], timeout=8) as response:
                token = re.search(r"#token=([\w-]+)", json.load(response)["Text"])[1]
            post_json(http, "auth/verify-email", {"token": token})
            return email, password
        time.sleep(0.35)
    raise AssertionError("The test account verification email did not arrive.")


def enable_test_mfa(http, email, password):
    csrf = post_json(http, "auth/login", {"email": email, "password": password})["csrf_token"]
    post_json(http, "auth/step-up", {"password": password}, csrf)
    setup = post_json(http, "me/mfa/setup", {}, csrf)
    step = (int(time.time()) // 30).to_bytes(8, "big")
    digest = hmac.digest(base64.b32decode(setup["secret"]), step, "sha1")
    skip = digest[-1] & 15
    number = (int.from_bytes(digest[skip:skip+4], "big") & 0x7fffffff) % 1000000
    codes = post_json(http, "me/mfa/confirm", {"token": setup["token"], "code": f"{number:06d}"}, csrf)
    post_json(http, "auth/logout", {}, csrf)
    return codes["recovery_codes"][0]


def shop_form(http, path, values):
    req = Request(SHOP_ENDPOINT + path, urlencode(values).encode(),
                  {"Origin": SHOP, "Host": "shop.localhost:8091"})
    with http.open(req, timeout=10) as response:
        return response.read().decode()


class Phone:
    def __init__(self, adb, serial):
        self.command = [adb, "-s", serial]
        if not serial.startswith("emulator-") or self.run("shell", "getprop", "ro.kernel.qemu").strip() != "1":
            raise RuntimeError("Use a disposable emulator for this test.")

    def run(self, *args):
        result = subprocess.run([*self.command, *args], capture_output=True, timeout=20)
        if result.returncode:
            raise RuntimeError("ADB command failed: " + args[0])
        return result.stdout.decode("utf-8", errors="replace")

    def nodes(self):
        raw = self.run("exec-out", "uiautomator", "dump", "/dev/tty")
        start, end = raw.find("<hierarchy"), raw.rfind("</hierarchy>")
        if start < 0 or end < start:
            return []
        return list(ET.fromstring(raw[start:end + len("</hierarchy>")]).iter("node"))

    def find(self, matches, description):
        for _ in range(6):
            for node in self.nodes():
                if matches(node.attrib):
                    return node.attrib
            time.sleep(0.2)
        raise AssertionError("Control not found: " + description)

    def tap(self, node):
        x1, y1, x2, y2 = map(int, re.findall(r"\d+", node["bounds"]))
        self.run("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))

    def click(self, label):
        self.tap(self.find(lambda n: n["enabled"] == "true" and (
            n["text"] == label or n["content-desc"] == label or n["content-desc"].startswith(label + ". ")), label))

    def input_fields(self, values):
        fields = [n.attrib for n in self.nodes() if n.get("class") == "android.widget.EditText"]
        assert len(fields) >= len(values), "Missing form field"
        for field, value in zip(fields, values):
            self.tap(field)
            self.run("shell", "input", "text", value)


def wifi_target(value):
    match = re.fullmatch(r"https://([0-9.]+)(?::([1-9][0-9]{0,4}))?#([0-9a-fA-F]{64})", value)
    if match:
        try:
            ip = ipaddress.IPv4Address(match[1])
        except ValueError:
            ip = None
        private_ranges = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        port = int(match[2] or 443)
        if ip and port <= 65535 and any(ip in ipaddress.ip_network(cidr) for cidr in private_ranges):
            server = str(ip) if port == 443 else f"{ip}:{port}"
            return f"https://{server}#{match[3].lower()}"
    raise argparse.ArgumentTypeError("Supply the local gateway's HTTPS IPv4 address and SHA-256 fingerprint.")


def has_text(nodes, text):
    return any(n.get("text") == text for n in nodes)


def configure_wifi(phone, url):
    assert not phone.run("reverse", "--list").strip(), "Remove reverse tunnels on the test emulator before Wi-Fi QA."
    origin, pin = url.split("#")
    bad_pin = ("1" if pin[0] == "0" else "0") + pin[1:]
    bad_url = origin + "#" + bad_pin
    deep_link = "ukrytie://connect?url=" + quote(bad_url, safe="")
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", deep_link, "-p", APP)
    phone.find(lambda n: n["text"] == bad_url and n["class"] == "android.widget.EditText", "pairing-link preview")
    assert not has_text(phone.nodes(), "Вход в Твин")
    phone.click("Подключиться по Wi-Fi")
    phone.find(lambda n: n["text"].startswith("Не удалось подтвердить сертификат сервера."), "certificate mismatch")
    assert not has_text(phone.nodes(), "Вход в Твин")

    field = phone.find(lambda n: n["text"] == bad_url and n["class"] == "android.widget.EditText", "server field")
    phone.tap(field)
    phone.run("shell", "input", "keycombination", "KEYCODE_CTRL_LEFT", "KEYCODE_A")
    phone.run("shell", "input", "text", url)
    phone.find(lambda n: n["text"] == url, "correct LAN address and fingerprint")
    if "mInputShown=true" in phone.run("shell", "dumpsys", "input_method"):
        phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
    phone.click("Подключиться по Wi-Fi")
    phone.find(lambda n: n["text"] == "Вход в Твин", "confirmed Wi-Fi connection")
    phone.find(lambda n: n["text"] == origin, "connected LAN origin")
    phone.run("shell", "am", "force-stop", APP)
    phone.run("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")
    phone.find(lambda n: n["text"] == "Вход в Твин", "login after restart")
    phone.find(lambda n: n["text"] == origin, "saved LAN origin after restart")
    assert not phone.run("reverse", "--list").strip()
    print("PASS untrusted certificate rejected before login; pinned Wi-Fi host retained across restart", flush=True)


def check_mail(phone, mfa):
    phone.find(lambda n: n["text"] == "Вход в Твин", "login")
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    second_factor = enable_test_mfa(http, email, password) if mfa else None
    phone.input_fields([email, password])
    phone.click("Войти")
    if second_factor:
        phone.find(lambda n: n["text"] == "Подтверждение входа", "second factor")
        phone.input_fields([second_factor])
        phone.click("Подтвердить вход")
    phone.click("Создать адрес")
    label = "AndroidShop" + secrets.token_hex(3)
    phone.find(lambda n: n["class"] == "android.widget.EditText", "new address")
    phone.input_fields([label, "shop.localhost"])
    phone.click("Создать адрес")
    alias = phone.find(lambda n: re.fullmatch(r"[a-z2-7]{16}@alias\.twin\.test", n["text"]), "issued alias")["text"]
    phone.click("Назад")
    phone.click(label)
    phone.click("Скопировать адрес")
    assert "Письмо отправлено" in shop_form(http, "/register", {"email": alias})
    for _ in range(6):
        phone.click("Обновить письма")
        if any(n.get("text") == TITLE or n.get("content-desc", "").startswith(TITLE + ". ") for n in phone.nodes()):
            break
        time.sleep(0.35)
    phone.click(TITLE)
    node = phone.find(lambda n: re.fullmatch(r"[0-9]{6}", n["text"]), "registration code")
    phone.click("Скопировать код")
    phone.click("Назад")
    phone.click("Назад")
    phone.click("Создать адрес")
    draft = phone.find(lambda n: n["class"] == "android.widget.EditText", "empty draft field")
    phone.tap(draft)
    phone.run("shell", "input", "keyevent", "KEYCODE_PASTE")
    copied = phone.find(lambda n: n["class"] == "android.widget.EditText" and n["text"] == node["text"], "pasted code")
    assert "Регистрация подтверждена" in shop_form(http, "/confirm", {"code": copied["text"]})
    phone.click("Назад")
    phone.click("Выйти")
    phone.find(lambda n: n["text"] == "Вход в Твин", "signed out")
    print("PASS Android login, create an alias, open its mail, copy the SMTP code and confirm at the shop")


def run(adb, serial, mfa, wifi):
    phone = Phone(adb, serial)
    if wifi:
        configure_wifi(phone, wifi)
        check_mail(phone, mfa)
        assert not phone.run("reverse", "--list").strip()
        return
    existing = phone.run("reverse", "--list").splitlines()
    created = not any(line.split()[1:2] == ["tcp:8080"] for line in existing)
    if created:
        phone.run("reverse", "tcp:8080", "tcp:8080")
    else:
        assert any(line.split()[1:] == ["tcp:8080", "tcp:8080"] for line in existing), "Device port 8080 is in use."
    try:
        phone.run("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")
        if has_text(phone.nodes(), "Вход в Твин"):
            phone.click("Изменить подключение")
        phone.click("Подключиться по USB")
        check_mail(phone, mfa)
    finally:
        if created:
            phone.run("reverse", "--remove", "tcp:8080")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--mfa", action="store_true", help="Enable MFA on the synthetic account before mobile sign-in")
    cli.add_argument("--wifi", type=wifi_target, help="Desktop-generated HTTPS pairing string for a LAN test")
    options = cli.parse_args()
    run(options.adb, options.serial, options.mfa, options.wifi)
