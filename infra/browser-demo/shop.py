"""Form fixture for the local Compose profile. Its only mail route is the test ingress."""
import base64
import hashlib
import html
import hmac
import re
import secrets
import smtplib
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs

ORIGIN = "http://shop.localhost:8091"
ALIAS = re.compile(r"[a-z2-7]{16}@alias\.ukrytie\.test", re.ASCII)
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f3f7;color:#292633;font:16px/1.5 system-ui,sans-serif}
main{width:min(440px,calc(100% - 32px));margin:8vh auto;padding:26px;border:1px solid #e1dce9;border-radius:16px;background:white}
nav{display:flex;flex-wrap:wrap;gap:14px}a{color:#6948b0}h1{font-size:30px;line-height:1.13;letter-spacing:-.04em;margin:22px 0 8px}
p{color:#625a6e}label{display:block;font-weight:600;margin-bottom:6px}input{width:100%;padding:11px 12px;border:1px solid #aaa1b7;border-radius:7px;font:inherit}
button{margin-top:16px;border:0;border-radius:8px;padding:10px 14px;background:#6948b0;color:white;cursor:pointer;font:inherit}
small{display:block;color:#716b7c;margin-top:18px}strong{overflow-wrap:anywhere}
"""
NAV = ('<nav aria-label="Учебный магазин"><a href="/register">Регистрация</a>'
       '<a href="/register/password">Регистрация с паролем</a>'
       '<a href="/login">Вход по email</a><a href="/login/password">Вход с паролем</a></nav>')
# Unnamed controls participate in browser validation but their values never enter the request.
PASSWORD_FORM = ('<h1>Вход с паролем</h1><p>Введите учебные логин и пароль или заполните их из карточки. '
                 'Чтобы сохранить введённые данные в Укрытии, выберите «Запомнить этот вход».</p><form action="/login/password" method="post">'
                 '<label for="login">Логин</label><input id="login" type="text" autocomplete="username" required>'
                 '<label for="site-password">Пароль сайта</label>'
                 '<input id="site-password" type="password" autocomplete="current-password" required>'
                 '<button>Проверить заполнение</button></form>'
                 '<small>Браузер проверит заполнение обоих полей. Учебный магазин получит пустую форму.</small>')
CHECK_PASSWORDS = """
const first = document.getElementById("new-password");
const again = document.getElementById("repeat-password");
function checkMatch() {
  again.setCustomValidity(again.value && again.value !== first.value ? "Пароли должны совпадать." : "");
}
first.addEventListener("input", checkMatch);
again.addEventListener("input", checkMatch);
"""
CHECK_HASH = base64.b64encode(hashlib.sha256(CHECK_PASSWORDS.encode("utf-8")).digest()).decode("ascii")
REGISTER_PASSWORD = ('<h1>Регистрация с паролем</h1><p>Откройте Укрытие на панели браузера, '
                     'чтобы создать адрес и сгенерировать пароль для магазина.</p>'
                     '<form action="/register" method="post"><label for="email">Электронная почта</label>'
                     '<input id="email" name="email" type="email" autocomplete="email" required>'
                     '<label for="new-password">Пароль</label><input id="new-password" type="password" '
                     'autocomplete="new-password" minlength="16" maxlength="64" required>'
                     '<label for="repeat-password">Повторите пароль</label><input id="repeat-password" '
                     'type="password" autocomplete="new-password" minlength="16" maxlength="64" required>'
                     '<button>Получить письмо</button></form>'
                     '<small>Учебный магазин сверяет пароли в браузере и получает только адрес для письма.</small>'
                     f'<script>{CHECK_PASSWORDS}</script>')
VERIFY_FORM = ('<form action="/confirm" method="post"><label for="code">Код из письма</label>'
               '<input id="code" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" '
               'autocomplete="one-time-code" required><button>Подтвердить регистрацию</button></form>')
CHALLENGE_KEY = secrets.token_bytes(32)
CHALLENGE_TTL = 600


@dataclass
class Challenge:
    digest: bytes
    expires: float
    remaining: int = 5


challenges: dict[str, Challenge] = {}
challenge_lock = Lock()


def new_challenge():
    handle, code = secrets.token_urlsafe(24), f"{secrets.randbelow(1_000_000):06d}"
    with challenge_lock:
        now = time.monotonic()
        for key in [key for key, entry in challenges.items() if entry.expires <= now]:
            del challenges[key]
        if len(challenges) >= 256:
            return None
        signature = hmac.digest(CHALLENGE_KEY, (handle + code).encode(), "sha256")
        challenges[handle] = Challenge(signature, now + CHALLENGE_TTL)
    return handle, code


def check_code(handle, code):
    with challenge_lock:
        entry = challenges.get(handle)
        if not entry or entry.expires <= time.monotonic():
            return False
        entry.remaining -= 1
        signature = hmac.digest(CHALLENGE_KEY, (handle + code).encode(), "sha256")
        correct = hmac.compare_digest(entry.digest, signature)
        if correct or not entry.remaining:
            del challenges[handle]
        return correct


def form(login=False):
    heading = "Вход в учебный магазин" if login else "Регистрация в учебном магазине"
    help_text = ("Проверьте, какой адрес подставило расширение для этого сайта."
                 if login else "Создайте адрес рядом с полем и получите письмо в кабинете Укрытия.")
    hint = "username" if login else "email"
    # This fixture requests no passwords or real-world details.
    if login:
        return (f'<h1>{heading}</h1><p>{help_text}</p><form action="/login" method="post">'
                f'<label for="email">Электронная почта</label><input id="email" name="email" type="email" autocomplete="{hint}" required>'
                '<button>Проверить подстановку</button></form>')
    return (f'<h1>{heading}</h1><p>{help_text}</p><form action="/register" method="post">'
            f'<label for="email">Электронная почта</label><input id="email" name="email" type="email" autocomplete="{hint}" required>'
            '<button>Получить письмо</button></form><small>Письма отправляются только на адреса локального стенда.</small>')


def send_confirmation(alias, code):
    message = EmailMessage()
    message["From"] = "Учебный магазин <orders@shop.test>"
    message["To"] = alias
    message["Subject"] = "Регистрация в учебном магазине"
    message["Message-ID"] = make_msgid(domain="shop.test")
    message.set_content("Добро пожаловать! Это письмо отправлено на адрес учебной регистрации.\n\n"
                        f"Код подтверждения: {code}\n\nВведите его в магазине в течение 10 минут.")
    with smtplib.SMTP("ingress", 2525, timeout=6, local_hostname="shop.test") as smtp:
        smtp.send_message(message)


class Shop(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def page(self, fragment, status=200, cookie=None):
        text = ('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>Учебный магазин</title><style>{STYLE}</style></head>'
                f'<body><main>{NAV}{fragment}</main></body></html>').encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(text)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         f"script-src 'sha256-{CHECK_HASH}'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(text)

    def valid_host(self):
        return self.headers.get("Host", "").lower() == "shop.localhost:8091"

    def do_GET(self):
        if not self.valid_host() or self.path not in {"/", "/register", "/register/password", "/login", "/login/password"}:
            self.page("<h1>Страница не найдена</h1>", 404)
            return
        if self.path == "/register/password":
            self.page(REGISTER_PASSWORD)
        else:
            self.page(PASSWORD_FORM if self.path == "/login/password" else form(self.path == "/login"))

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") != ORIGIN:
            self.page("<h1>Откройте форму на сайте учебного магазина</h1>", 403)
            return
        if self.path not in {"/register", "/login", "/confirm", "/login/password"}:
            self.page("<h1>Страница не найдена</h1>", 404)
            return
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,4}", size) or int(size) > 1024:
            self.page("<h1>Неверная форма</h1>", 400)
            return
        if self.path == "/login/password":
            if int(size) == 0:
                self.page("<h1>Форма заполнена</h1><p>Браузер принял логин и пароль в учебной форме.</p>")
            else:
                self.page("<h1>Неверная форма</h1>", 400)
            return
        data = parse_qs(self.rfile.read(int(size)).decode("utf-8", errors="replace"))
        if self.path == "/confirm":
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except CookieError:
                pass
            session = cookie.get("shop_challenge")
            codes = data.get("code", [])
            if (session and len(codes) == 1 and re.fullmatch(r"[0-9]{6}", codes[0])
                    and check_code(session.value, codes[0])):
                self.page('<h1>Регистрация подтверждена</h1><a href="/login">Перейти ко входу</a>',
                          cookie="shop_challenge=; Path=/confirm; Max-Age=0; HttpOnly; SameSite=Strict")
            else:
                self.page("<h1>Проверьте код</h1><p>Если код устарел, запросите новое письмо на странице регистрации.</p>" + VERIFY_FORM, 400)
            return
        values = data.get("email", [])
        if len(values) != 1 or not ALIAS.fullmatch(values[0]):
            self.page("<h1>Нужен адрес локального Укрытия</h1><p>Создайте его через расширение в форме регистрации.</p>", 400)
            return
        if self.path == "/login":
            self.page(f"<h1>Поле заполнено</h1><p>В форме входа указан <strong>{html.escape(values[0])}</strong>.</p>")
            return
        challenge = new_challenge()
        if not challenge:
            self.page("<h1>Попробуйте немного позже</h1>", 429)
            return
        handle, code = challenge
        try:
            send_confirmation(values[0], code)
        except smtplib.SMTPRecipientsRefused:
            self.page("<h1>Адрес недоступен</h1><p>Проверьте в кабинете, включён ли приём писем.</p>", 422)
        except (OSError, smtplib.SMTPException):
            self.page("<h1>Письмо пока не отправлено</h1><p>Проверьте состояние локального почтового стенда.</p>", 503)
        else:
            self.page('<h1>Письмо отправлено</h1><p>Если вы начали регистрацию через расширение, '
                      'откройте его и нажмите «Подставить код из письма». Письмо также появится во входящих Укрытия.</p>'
                      '<p><a href="http://localhost:8080/#/inbox" target="_blank" rel="noopener">Открыть входящие</a></p>' + VERIFY_FORM,
                      cookie=f"shop_challenge={handle}; Path=/confirm; Max-Age={CHALLENGE_TTL}; HttpOnly; SameSite=Strict")
            return
        with challenge_lock:
            challenges.pop(handle, None)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8091), Shop).serve_forever()

