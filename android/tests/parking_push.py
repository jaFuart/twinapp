"""Opt-in live FCM check for a disposable Android 15 emulator and test pass.

Open Parking on the emulator, enable signals and wait for push registration.
The test obtains the QR exclusively from that app's own PDF, sends one signal,
answers in SystemUI, checks the guest response and closes the conversation.
No operator access, credentials, command-line QR or recipient is needed.
"""
import argparse
import json
import re
import secrets
import subprocess
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from local_mail import APP, Phone
from local_parking import keys, notification_action, wait_for
from local_parking_print import save_document

SITE = "https://twinapp.ru"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check(phone):
    def items():
        return phone.run("shell", "cmd", "notification", "list").splitlines()

    def no_poller():
        return not any(f"|{APP}|101|" in item for item in items())

    def stopped():
        result = subprocess.run([*phone.command, "shell", "pidof", APP], capture_output=True, timeout=8)
        return result.returncode == 1 and not result.stdout.strip()

    def in_background():
        stack = phone.run("shell", "dumpsys", "activity", "activities")
        top = [line for line in stack.splitlines() if "mResumedActivity:" in line or "topResumedActivity=" in line]
        return bool(top) and all(APP not in line for line in top)

    def push_ready():
        return any(node.get("package") == APP and node.get("text", "").startswith("Push-уведомления включены")
                   for node in phone.nodes())

    if not __debug__ or phone.run("shell", "getprop", "ro.build.version.sdk").strip() != "35":
        raise RuntimeError("Run on a disposable Android 15 emulator with assertions enabled")
    wait_for(push_ready, 30)
    assert no_poller() and not keys(phone)
    url = save_document(phone, False, origin=SITE)
    match = re.fullmatch(r"https://twinapp[.]ru/park#([a-zA-Z0-9_-]{32})", url)
    if not match:
        raise RuntimeError("Expected this emulator's public test pass")
    guest = build_opener(ProxyHandler({}), NoRedirect())
    ticket = {"code": match[1], "guest": secrets.token_urlsafe(32)}

    def request(action, body):
        req = Request(SITE + "/api/v1/parking/guest/" + action, json.dumps(body).encode(),
                      {"Origin": SITE, "Content-Type": "application/json"})
        with guest.open(req, timeout=15) as result:
            return json.load(result)

    assert request("check", {"code": ticket["code"]}) == {"live": True}
    phone.run("shell", "input", "keyevent", "KEYCODE_HOME")
    phone.run("shell", "am", "stop-app", APP)
    wait_for(stopped, 15)
    assert in_background() and no_poller() and not keys(phone)
    start = time.monotonic()
    try:
        assert request("send", {**ticket, "reason": "window"})["state"] == "sent"
        wait_for(lambda: len(keys(phone)) == 1, 75)
        assert in_background() and no_poller()
        print(f"PASS cold push in {time.monotonic() - start:.2f}s including HTTPS and detection", flush=True)
        notification_action(phone, "Открыто окно", "Спасибо, проверю")
        wait_for(lambda: request("status", ticket).get("answer") == 0, 25)
        wait_for(lambda: not keys(phone), 20)
        assert in_background() and no_poller()
        print("PASS guest received the direct reply with Twin in background", flush=True)
    finally:
        phone.run("shell", "cmd", "statusbar", "collapse")
        assert request("close", ticket)["state"] == "closed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--live-test-card", action="store_true", required=True,
                        help="Use only a disposable dedicated account. Sends one real parking notification.")
    args = parser.parse_args()
    check(Phone(args.adb, args.serial))
