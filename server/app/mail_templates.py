"""First-party notices only. Mail from a mask never goes through these templates."""
import json
import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from html import escape
from pathlib import Path
from string import Template

from .core import ALIAS_DOMAIN, PUBLIC_URL


_LAYOUT = Template(Path(__file__).with_name("mail_notice.html").read_text(encoding="utf-8"))
_LOGO = Path(__file__).with_name("mail_logo.png").read_bytes()
LINK_MINUTES = 30


@dataclass(frozen=True)
class Notice:
    subject: str
    category: str
    heading: str
    intro: str
    button: str
    note: str
    action: str = ""

    def link(self, token: str = "") -> str:
        if self.action and re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            return f"{PUBLIC_URL}/?action={self.action}#token={token}"
        if self.action or token:
            raise ValueError("Invalid notice token")
        return f"{PUBLIC_URL}/"


NOTICES = {
    "verify": Notice(
        "Подтвердите почту для входа в Твин", "Регистрация", "Подтвердите почту",
        "Остался один шаг до создания аккаунта. Откройте Твин и подтвердите этот адрес, чтобы входить с ним в кабинет.",
        "Подтвердить почту",
        "Если вы не регистрировались в Твине, просто удалите это письмо. Без подтверждения войти не получится.",
        "verify-email",
    ),
    "reset": Notice(
        "Восстановление пароля в Твине", "Безопасность", "Создайте новый пароль",
        "Мы получили запрос на восстановление доступа к Твину. По ссылке вы сможете задать новый пароль для входа.",
        "Создать новый пароль",
        "Если вы не запрашивали сброс, не переходите по ссылке. Ваш пароль останется прежним.",
        "reset",
    ),
    "forwarding": Notice(
        "Подтвердите адрес для пересылки из Твина", "Пересылка", "Подключите пересылку",
        "Хотите получать здесь письма с почтовых масок Твина? Войдите в свой аккаунт и подтвердите этот адрес.",
        "Подтвердить пересылку",
        "Если вы не настраивали пересылку, удалите это письмо. Пересылка на этот адрес не включится.",
        "forwarding",
    ),
    "email_change": Notice(
        "Подтвердите новую почту для входа", "Безопасность", "Подтвердите новый адрес",
        "Вы указали новую почту для входа в Твин. Подтвердите смену в кабинете, чтобы входить с этим адресом.",
        "Подтвердить адрес",
        "Если вы не меняли почту, не переходите по ссылке. Адрес для входа останется прежним.",
        "email-change",
    ),
    "password_changed": Notice(
        "Пароль изменён", "Безопасность", "Пароль изменён",
        "Вы сменили пароль для входа в Твин. Мы завершили все прежние сеансы. При следующем входе используйте новый пароль.",
        "Открыть Твин",
        "Если вы не меняли пароль, восстановите доступ через форму входа и проверьте безопасность своей почты.",
    ),
    "forwarding_changed": Notice(
        "Пересылка изменена", "Пересылка", "Пересылка изменена",
        "Владелец аккаунта Твина выбрал другую почту для пересылки. Новые письма с его масок сюда больше не поступят.",
        "Открыть Твин",
        "Если это ваш аккаунт и вы не меняли адрес, смените пароль и проверьте настройки пересылки.",
    ),
    "email_changed": Notice(
        "Изменена почта входа", "Безопасность", "Адрес для входа изменён",
        "Теперь для входа в Твин нужен новый адрес. Мы отправили это уведомление на прежнюю почту, чтобы вы знали об изменении.",
        "Открыть Твин",
        "Если вы не меняли адрес, проверьте безопасность почты и смените пароль в Твине, если у вас остался доступ.",
    ),
    "help": Notice(
        "Как ответить от псевдонима", "Почта", "Ответьте с маски",
        "Откройте «Входящие» в Твине, выберите нужное письмо и нажмите «Ответить». Собеседник увидит адрес маски.",
        "Открыть Твин",
        "Ответ из обычной почты не пересылается собеседнику. Не указывайте личный адрес в тексте или подписи.",
    ),
    "test": Notice(
        "Твин — проверка нового оформления", "Тестовое письмо", "Письмо от Твина",
        "По вашему запросу мы отправили это письмо, чтобы проверить доставку и новое оформление уведомлений.",
        "Открыть Твин",
        "Ничего подтверждать не нужно. Это письмо не меняет настройки вашего аккаунта.",
    ),
}


def notice_payload(key: str, token: str = "") -> tuple[str, str]:
    """Keep the rendered HTML and inline image out of the encrypted outbox."""
    notice = NOTICES[key]
    return notice.subject, json.dumps({"v": 1, "template": key, "url": notice.link(token)})


def add_notice(message: EmailMessage, notice: Notice, url: str) -> None:
    lifetime = f"Ссылка действует {LINK_MINUTES} минут." if notice.action else ""
    plain = [notice.heading, notice.intro, f"{notice.button}\n{url}", lifetime, notice.note, "Твин"]
    message.set_content("\n\n".join(filter(None, plain)), charset="utf-8", cte="base64")
    logo = make_msgid(domain=ALIAS_DOMAIN)
    html = _LAYOUT.substitute(
        title=escape(notice.subject), category=escape(notice.category), heading=escape(notice.heading),
        intro=escape(notice.intro), cta=escape(notice.button), url=escape(url), note=escape(notice.note),
        lifetime=f'<p style="margin:14px 0 0;color:#625e72;font-size:14px;line-height:20px">{lifetime}</p>' if lifetime else "",
        logo=logo[1:-1],
    )
    message.add_alternative(html, subtype="html", charset="utf-8", cte="base64")
    message.get_payload()[-1].add_related(_LOGO, maintype="image", subtype="png", cid=logo, disposition="inline")


def apply_service_body(message: EmailMessage, subject: str, payload: str) -> bool:
    if not payload.startswith("{"):
        # Older deployments queued complete plain text, including any action URL.
        message.set_content(payload, charset="utf-8")
        return True
    try:
        data = json.loads(payload)
        notice = NOTICES[data["template"]]
        url = data["url"]
        if data["v"] != 1 or notice.subject != subject or not isinstance(url, str):
            return False
        token = url.partition("#token=")[2]
        if notice.link(token) != url:
            return False
    except (ValueError, KeyError, TypeError):
        return False
    add_notice(message, notice, url)
    return True
