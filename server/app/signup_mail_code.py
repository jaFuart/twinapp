"""Identify a single numeric signup code in an email selected by its owner or by a signup ticket."""
import re


SIGNUP = re.compile(
    r"регистраци[а-яё]*|зарегистрир|(?:подтверд|провер|верификаци)[а-яё]*\s+(?:(?:ваш|сво|электронн|адрес)[а-яё]*\s+){0,3}(?:почт|e-?mail)"
    r"|(?:подтверждени[ея]|активаци[яию]|активируйте|создани[ея])\s+(?:ваш[а-яё]*\s+)?(?:аккаунт|уч[её]тн)"
    r"|\b(?:registration|sign[\s-]?up|activat(?:e|ion) (?:your |this )?account|account (?:activation|verification)|"
    r"(?:verify|confirm) (?:your |this |the )?(?:e-?mail(?: address)?|(?:new )?account)|e-?mail (?:verification|confirmation))\b", re.I)
OTHER_PURPOSE = re.compile(
    r"\b(?:sign[\s-]?in|log[\s-]?(?:in|on)|reset|recovery|recover|payment|purchase|transaction|transfer|withdrawal|"
    r"mfa|2fa|authentication|new device|multi[- ]factor|two[- ](?:factor|step)|password (?:change|reset)|chang(?:e|ing) (?:your )?(?:e-?mail|password)|"
    r"new e-?mail address|(?:discount|referral|promo|coupon|postal|zip) code)\b"
    r"|для входа|код входа|\bвход(?:а|е)?\b|войдите|авторизаци|аутентификаци|нов[а-яё]*\s+устройств|сброс|восстанов[а-яё]*|смен[а-яё]*\s+(?:парол|адрес|почт)|"
    r"измен[а-яё]*\s+(?:парол|адрес|почт)|(?:нов[а-яё]*\s+)(?:адрес|почт)|плат[её]ж|оплат|покупк|перевод|подтверждение операции|двухфактор|промокод|код скидки", re.I)
CODE_LABEL = (
    r"(?:\b(?:verification|confirmation|registration|activation|one[- ]time|security) (?:code|pin)"
    r"|(?:\bкод|\bпин)(?:\s+(?:для\s+)?(?:подтверждения|регистрации|проверки|активации|верификации))?"
    r"|\bcode|\bpin)"
)
NUMBER = r"(?<![\w.,-])([0-9]{4,8})(?![\w]|[.,-]\d)"
OWNER_LABEL = (r"\b(?:одноразовый\s+(?:код|пароль)|код\s+(?:подтверждения|проверки|(?:для\s+)?входа)|"
               r"(?:verification|confirmation|security|login)\s+code|one[- ]time\s+(?:code|password))")


def label_patterns(label):
    return (re.compile(label + r"\s*(?:(?:is|это)\s*)?[:：–—-]?\s*" + NUMBER, re.I),
            re.compile(NUMBER + r"\s*(?:(?:is|это)\s+)?(?:your\s+|ваш\s+)?" + label + r"\b", re.I))


SIGNUP_LABELS = label_patterns(CODE_LABEL)
OWNER_LABELS = label_patterns(OWNER_LABEL)
CODE_LINE = re.compile(r"^[ \t]*([0-9]{4,8})[ \t]*$", re.M)
ALTERNATIVES = re.compile(r"\b([0-9]{4,8})\s*(?:[,/|]|\b(?:and|or|и|или|либо)\b)\s*([0-9]{4,8})\b", re.I)
VERIFICATION_SUBJECT = re.compile(r"\b(?:confirm|verify|activation|verification|confirmation|code|pin)\b|подтверд|подтвержден|проверк|активаци|\bкод\b|\bпин\b", re.I)


def labelled_codes(text, patterns):
    return {match[1] for pattern in patterns for match in pattern.finditer(text)}


def signup_candidates(text, subject, body):
    codes = labelled_codes(text, SIGNUP_LABELS)
    # Some emails contain just the code below a verification subject. A standalone
    # order number or year inside a longer registration message is not a code.
    bare = CODE_LINE.fullmatch(body.strip())
    if bare and SIGNUP.search(subject) and VERIFICATION_SUBJECT.search(subject):
        codes.add(bare[1])
    return codes


def single_code(text, codes):
    if codes:
        codes.update(CODE_LINE.findall(text))
        for first, second in ALTERNATIVES.findall(text):
            if first in codes or second in codes:
                codes.update((first, second))
    return codes.pop() if len(codes) == 1 else None


def message_text(subject, body):
    return re.sub(r"https?://\S+", " ", subject + "\n" + body, flags=re.I)


def registration_code(subject, body):
    """None skips unrelated correspondence. A recognized but unsafe letter stops the lookup."""
    text = message_text(subject, body)
    if OTHER_PURPOSE.search(text):
        return {"state": "unavailable"}
    if not SIGNUP.search(text):
        return None
    code = single_code(text, signup_candidates(text, subject, body))
    return {"state": "ready", "code": code} if code else {"state": "unavailable"}


def owner_verification_code(subject, body):
    """Highlight one code in the specific inbox message the owner opened."""
    text = message_text(subject, body)
    if SIGNUP.search(text) and not OTHER_PURPOSE.search(text):
        return single_code(text, signup_candidates(text, subject, body))
    codes = labelled_codes(text, OWNER_LABELS)
    if not codes:
        return None
    # A second, differently labelled code in the same letter also makes the choice ambiguous.
    return single_code(text, codes | labelled_codes(text, SIGNUP_LABELS))
