"""Send a controlled sample to an existing local alias. Requires Python 3."""
import argparse
import re
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid


def main():
    parser = argparse.ArgumentParser(description="Доставить пример заказа в созданный вами локальный псевдоним")
    parser.add_argument("alias", help="Адрес из кабинета")
    parser.add_argument("--port", type=int, default=2525)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z2-7]{16}@alias\.ukrytie\.test", args.alias):
        parser.error("Нужен созданный в локальном кабинете адрес @alias.ukrytie.test.")
    message = EmailMessage()
    message["From"] = "Заказы книжного магазина <orders@bookshop.test>"
    message["To"] = args.alias
    message["Subject"] = "Ваш заказ готов к выдаче"
    message["Message-ID"] = make_msgid(domain="bookshop.test")
    message.set_content("Добрый день! Мы собрали ваш заказ. Подскажите, когда вам удобно его забрать?")
    with smtplib.SMTP("127.0.0.1", args.port, timeout=10, local_hostname="bookshop.test") as smtp:
        smtp.send_message(message)
    print("Локальный SMTP принял письмо. Откройте «Входящие» в своём кабинете.")


if __name__ == "__main__":
    main()
