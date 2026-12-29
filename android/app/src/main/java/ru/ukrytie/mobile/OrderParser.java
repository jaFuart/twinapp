package ru.ukrytie.mobile;

import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only structured shopping facts leave this parser. Never retain the input, even on failure. */
final class OrderParser {
    enum Type { ORDER, DELIVERY, RECEIPT }
    enum Status {
        ACCEPTED(Type.ORDER, "Заказ оформлен"), PAID(Type.ORDER, "Заказ оплачен"),
        PACKING(Type.ORDER, "Заказ собирают"), PACKED(Type.ORDER, "Заказ собран"),
        CANCELLED(Type.ORDER, "Заказ отменён"), RETURN(Type.ORDER, "Возврат оформлен"),
        SHIPPED(Type.DELIVERY, "Заказ отправлен"), TRANSIT(Type.DELIVERY, "Заказ в пути"),
        COURIER(Type.DELIVERY, "Заказ у курьера"), ARRIVED(Type.DELIVERY, "Курьер на месте"),
        READY(Type.DELIVERY, "Можно забирать"), DELIVERED(Type.DELIVERY, "Заказ доставлен"),
        DELAYED(Type.DELIVERY, "Доставка задерживается"), RECEIPT(Type.RECEIPT, "Электронный чек");
        final Type type;
        final String label;
        Status(Type type, String label) { this.type = type; this.label = label; }
    }

    static final class Fact {
        final Status status;
        final String number;
        final String amount;

        Fact(Status status, String number, String amount) {
            this.status = status;
            this.number = number;
            this.amount = amount;
        }

        String title() {
            return status.label + (number.isEmpty() ? "" : " · № " + number);
        }
    }

    private static final Pattern SPACES = Pattern.compile("[\\s\\p{Z}]+");
    private static final Pattern CONTROLS = Pattern.compile("[\\p{Cf}\\p{Cc}&&[^\\r\\n\\t]]");
    private static final Pattern SECRETS = Pattern.compile(
            "(?<![а-яa-z])(?:код(?:а|ом|ы)?|пин|парол[а-я]*|смс|otp|passcode|code|pin|cvc2?|cvv2?|2fa|password|sms)(?![а-яa-z])"
            + "|одноразов|авторизац|подтвердите вход|для входа|никому не|не сообщайте|верификац|аутентифик"
            + "|коды?\\s*(?:выдачи|получения|доступа|входа)|штрихкод|qr[- ]?код|секретн[а-я]* (?:слово|номер)"
            + "|назовите (?:его |цифры |номер )?(?:курьеру|сотруднику)|покажите (?:этот )?номер"
            + "|verification|log[ -]?in|sign[ -]?in|one[ -]?time|подтверждени[ея] (?:личности|операции)"
            + "|банковск|банк(?:а|е|ом)?\\b|остаток|баланс|списан|перевод средств|транзакц|по карте|на карту"
            + "|(?:visa|mastercard|мир|карта)\\s*[*•·\\d]|\\*{2,}\\s*\\d{3,}|(?:\\d[ -]?){16,}");
    private static final Pattern PROMO = Pattern.compile(
            "промокод|скидк|распродаж|реклам|купите|закажите|успейте|оформите заказ|заберите бонус|подарок при|sale\\b|discount|shop now");
    private static final Pattern NEGATIVE = Pattern.compile(
            "(?:^| )(?:еще )?не (?:был[аи]? |удалось |будет )?(?:достав|готов|принят|отправ|оформ|собран|оплачен|передан|получен|выдан)"
            + "|(?:not |failed to )(?:deliver|ready|ship|accept|confirm|pay)|ожидает оплаты|будет (?:доставлен|отправлен|готов|передан)"
            + "|готов[аы]? к отправке|может быть отменен|не сформирован|не приехал|не прибыл|доставлен[аоы]?\\s*\\?"
            + "|ожидаем[а-я]* (?:дата|время)|планируем достав|возможна задержка|будет (?:отменен|выдан|собран)"
            + "|(?:скоро |когда |как только )(?:заказ |посылка |курьер )?(?:будет|прибудет|достав|отправ|готов|приех)"
            + "|не (?:отменен|доставили|получили|выдали|был выдан|готовы|сможем)|если заказ");
    private static final Pattern SHOP = Pattern.compile(
            "(?<![а-яa-z])(?:заказ[а-я]*|посыл[а-я]*|отправлени[а-я]*|товар[а-я]*|доставк[а-я]*|курьер[а-я]*|пвз|пункт выдачи|order|shipment|parcel|package|delivery|courier)(?![а-яa-z])");
    private static final Pattern RECEIPT = Pattern.compile(
            "(?:электронн[а-я]*|кассов[а-я]*|фискальн[а-я]*|товарн[а-я]*) чек\\b|\\bчек (?:по |для |к |на |за |вашего |сформирован|готов|доступен|отправлен|покупки|№)"
            + "|\\breceipt\\b|^чек$");
    private static final Pattern SENT = Pattern.compile("(?<![а-яa-z])отправлен[аоы]?(?![а-яa-z])");
    private static final Pattern REFERENCE = Pattern.compile(
            "(?<![а-яa-z])(?:заказ(?:а|у|е|ом|ы)?|посылк[аиуе]|отправлени[еяю]|трек(?:-номер)?|order|parcel|shipment)"
            + "(?:\\s*(?:номер|number|no\\.?))?\\s*(?:[:№#-]\\s*){0,2}([a-zа-я]{0,4}-?[0-9][0-9a-zа-я-]{0,23})(?![a-zа-я0-9-])");
    private static final Pattern NAMED_REFERENCE = Pattern.compile(
            "(?:№|#)\\s*([a-zа-я]{0,4}-?[0-9][0-9a-zа-я-]{0,23})(?![a-zа-я0-9-])");
    private static final Pattern CURRENCY = Pattern.compile(
            "(?<![0-9.,-])([0-9]{1,3}(?: [0-9]{3}){1,2}|[0-9]{1,8})([.,][0-9]{1,2})? ?(₽|руб(?:\\.|ля|лей)?\\b|rub\\b|₸|тг\\b|тенге\\b|byn\\b)");
    private static final Pattern UNSAFE_APP = Pattern.compile(
            "bank|банк|wallet|кошел[её]к|authenticator|аутентифик|authy|password|парол|passkey|keepass|bitwarden|1password|lastpass"
            + "|gosuslug|госуслуг|сбер|sber|тинькофф|tinkoff|vtb|втб|alfa[.-]?mobile|mirpay|мир пэй|qiwi|yoomoney"
            + "|raiffeisen|райффайзен|tinkov|rshb|россельхоз|otp[.-]?auth|андроид otp|duo mobile|aegis|proton pass"
            + "|financ|финанс|кредит|broker|брокер|sms|dialer|messaging|mms|whatsapp|telegram|signal messenger|org\\.thoughtcrime"
            + "|android\\.settings|android\\.systemui|android\\.permissioncontroller|\\.autofill\\b|browser|chrome|firefox");

    static boolean allowedSource(String pkg, String label) {
        return pkg != null && !pkg.isEmpty() && label != null && !label.isEmpty()
                && !UNSAFE_APP.matcher((pkg + " " + label).toLowerCase(Locale.ROOT)).find();
    }

    static String normalize(String s) {
        return SPACES.matcher(CONTROLS.matcher(s).replaceAll("")).replaceAll(" ").trim()
                .toLowerCase(Locale.ROOT).replace('ё', 'е').replace('\u2011', '-').replace('\u2013', '-');
    }

    static Fact parse(String title, String body) {
        if (title == null || body == null || title.length() + body.length() > 4096) return null;
        String s = normalize(title + " " + body);
        if (s.isEmpty() || SECRETS.matcher(s).find() || PROMO.matcher(s).find()) return null;
        boolean receipt = RECEIPT.matcher(s).find();
        if (NEGATIVE.matcher(s).find() || (!receipt && !SHOP.matcher(s).find())) return null;
        Status status = receipt ? Status.RECEIPT : status(s);
        if (status == null) return null;
        String number = number(s, receipt);
        if (number == null) return null;
        return new Fact(status, number, (receipt || status == Status.PAID) ? amount(s) : "");
    }

    private static boolean contains(String s, String... variants) {
        for (String pattern : variants) if (s.contains(pattern)) return true;
        return false;
    }

    private static Status status(String s) {
        if (contains(s, "отменен", "отменили", "отмена заказа", "cancelled", "canceled")) return Status.CANCELLED;
        if ((s.contains("возврат") && contains(s, "оформлен", "принят", "подтвержден"))
                || contains(s, "вернули деньги", "refunded")) return Status.RETURN;
        if (contains(s, "задержива", "задержка", "перенесен", "перенесли", "delayed")) return Status.DELAYED;
        if (contains(s, "готов к выдаче", "готова к выдаче", "готовы к выдаче", "готов к получению", "готова к получению",
                "готовы к получению", "можно забрать", "можете забрать", "можно забирать", "заберите заказ", "забирайте заказ",
                "ждет вас в", "ждет в пвз", "ждут в пвз", "ждет в пункте", "ждет получения", "ожидает выдачи",
                "прибыл в пункт", "прибыла в пункт", "поступил в пункт", "поступила в пункт",
                "доставлен в пвз", "доставлена в пвз", "прибыл в пвз", "прибыла в пвз", "доставлен в пункт выдачи",
                "доставлена в пункт выдачи", "посылка в пункте выдачи", "заказ в пункте выдачи",
                "доставлен в постамат", "доставлена в постамат", "ready for pickup", "ready for pick-up")) return Status.READY;
        if (contains(s, "курьер на месте", "курьер приехал", "курьер прибыл", "courier has arrived")) return Status.ARRIVED;
        if (contains(s, "заказ получен магазином")) return Status.ACCEPTED;
        if (contains(s, "доставлен", " выдан", "заказ получен", "заказ вручен", "посылка вручена", "доставили заказ",
                "доставили ваш заказ", "delivered")) return Status.DELIVERED;
        if (contains(s, "передан курьер", "передана курьер", "передали курьер", "у курьера", "курьер едет", "курьер уже",
                "курьер в пути", "курьер забрал", "курьер выехал", "out for delivery")) return Status.COURIER;
        if (contains(s, "в пути", "едет к вам", "направляется к вам", "отслеживайте доставку",
                "in transit", "on the way")) return Status.TRANSIT;
        if (SENT.matcher(s).find() || contains(s, "отправили", "передан в доставку", "передали в доставку", "shipped",
                "передан службе доставки", "передана службе доставки", "передали в службу доставки", "dispatched")) return Status.SHIPPED;
        if (contains(s, "собран", "собрали", "упакован", "packed")) return Status.PACKED;
        if (contains(s, "собираем", "собирается", "на сборке", "собирают", "начали сборку", "processing")) return Status.PACKING;
        if (contains(s, "оплачен", "оплата прошла", "оплата получена", "order paid", "payment received")) return Status.PAID;
        if (contains(s, "оформлен", "оформили", "принят", "приняли", "подтвержден", "подтвердили", "создан",
                "спасибо за заказ", "order placed", "confirmed", "accepted")) return Status.ACCEPTED;
        return null;
    }

    private static String number(String text, boolean receipt) {
        Matcher refs = REFERENCE.matcher(text);
        if (!refs.find()) {
            if (receipt) return "";
            refs = NAMED_REFERENCE.matcher(text);
            if (!refs.find()) return "";
        }
        String id = refs.group(1);
        if (id.endsWith("-") || id.contains("--") || id.matches(".*[0-9]{14,}.*")) return null;
        if (priceOrDate(text, refs)) return "";
        while (refs.find()) if (!refs.group(1).equals(id)) return null;
        return id.toUpperCase(Locale.ROOT);
    }

    private static boolean priceOrDate(String text, Matcher ref) {
        String prefix = text.substring(ref.start(), ref.start(1));
        if (contains(prefix, "№", "#", "номер", "number")) return false;
        int end = ref.end(1);
        if (end + 1 < text.length() && ".:/".indexOf(text.charAt(end)) >= 0
                && Character.isDigit(text.charAt(end + 1))) return true;
        return CURRENCY.matcher(text).region(ref.start(1), text.length()).lookingAt();
    }

    static boolean samePrice(String a, String b) {
        if (a.equals(b)) return true;
        return priceKey(a).equals(priceKey(b));
    }

    private static String priceKey(String amount) {
        return amount.replace(" ", "").replaceFirst(",00(?=\\D)", "").replaceFirst(",([0-9])0(?=\\D)", ",$1");
    }

    private static String formattedAmount(Matcher money) {
        String unit = money.group(3);
        String currency = unit.equals("₸") || unit.equals("тг") || unit.equals("тенге") ? "₸" : unit.equals("byn") ? "BYN" : "₽";
        String value = money.group(1) + (money.group(2) == null ? "" : money.group(2).replace('.', ','));
        return value + " " + currency;
    }

    private static String amount(String text) {
        // A three-digit order number immediately before a price is not a thousands group.
        Matcher refs = REFERENCE.matcher(text);
        StringBuffer withoutNumber = new StringBuffer();
        while (refs.find()) if (!priceOrDate(text, refs)) refs.appendReplacement(withoutNumber, " ");
        refs.appendTail(withoutNumber);
        Matcher money = CURRENCY.matcher(NAMED_REFERENCE.matcher(withoutNumber).replaceAll(" "));
        if (!money.find()) return "";
        String value = formattedAmount(money);
        while (money.find()) if (!samePrice(value, formattedAmount(money))) return "";
        return value;
    }
}
