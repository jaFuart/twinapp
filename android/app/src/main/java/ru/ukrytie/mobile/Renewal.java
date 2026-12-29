package ru.ukrytie.mobile;

import java.time.LocalDate;
import java.time.YearMonth;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/** Calendar dates and integer kopecks, shared with the web calendar. */
final class Renewal {
    static final Locale RU = new Locale("ru", "RU");
    static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("d MMMM uuuu", RU);
    static final DateTimeFormatter SHORT = DateTimeFormatter.ofPattern("d MMMM", RU);
    static final DateTimeFormatter MONTH = DateTimeFormatter.ofPattern("LLLL uuuu", RU);
    private static final Pattern LONG_NUMBER = Pattern.compile("(?:[0-9][ -]*){12}");
    private static final Pattern ID = Pattern.compile("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}");

    enum Period {
        MONTH("Каждый месяц", 1), WEEK("Каждую неделю", 0), QUARTER("Раз в квартал", 3),
        YEAR("Ежегодно", 12), ONCE("Один раз", 0);
        final String label;
        final int months;
        Period(String label, int months) { this.label = label; this.months = months; }
        String wire() { return name().toLowerCase(Locale.ROOT); }

        LocalDate next(LocalDate first, LocalDate from) {
            if (!first.isBefore(from)) return first;
            if (this == ONCE) return null;
            if (this == WEEK) return first.plusWeeks((ChronoUnit.DAYS.between(first, from) + 6) / 7);
            long elapsed = ChronoUnit.MONTHS.between(YearMonth.from(first), YearMonth.from(from));
            long offset = (elapsed / months) * months;
            // Keep the original day even when a short month clamps one occurrence.
            LocalDate candidate = first.plusMonths(offset);
            return candidate.isBefore(from) ? first.plusMonths(offset + months) : candidate;
        }
    }

    final String id, name, identity, cardName, last4;
    final int version, amount, noticeDays;
    final LocalDate first;
    final Period period;
    final boolean active;

    Renewal(String id, int version, String name, int amount, LocalDate first, Period period,
            int notice, String identity, String cardName, String last4, boolean active) {
        if (id.isEmpty() ? version != 0 : !validId(id) || version < 1)
            throw new IllegalArgumentException("Недоступная версия подписки.");
        if (!validName(name)) throw new IllegalArgumentException("Укажите название сервиса без номера карты.");
        if (amount < 1 || amount > 999999999) throw new IllegalArgumentException("Проверьте сумму платежа.");
        if (first == null || first.getYear() < 2000 || first.getYear() > 2199 || period == null)
            throw new IllegalArgumentException("Выберите дату с 2000 по 2199 год.");
        if (notice < 0 || notice > 30) throw new IllegalArgumentException("Выберите от 0 до 30 дней.");
        if (!identity.isEmpty() && !validId(identity)) throw new IllegalArgumentException("Выберите маску заново.");
        if (!validCardName(cardName)) throw new IllegalArgumentException("Для карты укажите только название, без номера или кода.");
        if (!last4.isEmpty() && !last4.matches("[0-9]{4}"))
            throw new IllegalArgumentException("Оставьте поле пустым или укажите ровно четыре цифры.");
        this.id = id;
        this.version = version;
        this.name = name;
        this.amount = amount;
        this.first = first;
        this.period = period;
        noticeDays = notice;
        this.identity = identity;
        this.cardName = cardName;
        this.last4 = last4;
        this.active = active;
    }

    static boolean validId(String value) { return value != null && ID.matcher(value).matches(); }

    static boolean validName(String text) {
        return !text.trim().isEmpty() && text.codePointCount(0, text.length()) <= 80
                && text.codePoints().noneMatch(Renewal::control) && !LONG_NUMBER.matcher(text).find();
    }

    static boolean validCardName(String text) {
        return text.codePointCount(0, text.length()) <= 40 && text.codePoints().noneMatch(Renewal::control)
                && text.codePoints().filter(Character::isDigit).count() <= 2;
    }

    private static boolean control(int ch) {
        return ch < 32 || ch == 127 || (ch >= 0xd800 && ch <= 0xdfff);
    }

    static int kopecks(String raw) {
        String s = raw.trim().replace(',', '.');
        if (!s.matches("[0-9]{1,7}([.][0-9]{1,2})?")) return -1;
        int split = s.indexOf('.');
        if (split < 0) return Integer.parseInt(s) * 100;
        return Integer.parseInt(s.substring(0, split)) * 100
                + Integer.parseInt((s.substring(split + 1) + "0").substring(0, 2));
    }

    static String decimal(long value) {
        long fraction = value % 100;
        return Long.toString(value / 100) + (fraction == 0 ? "" : (fraction < 10 ? ",0" : ",") + fraction);
    }

    static String money(long value) {
        StringBuilder text = new StringBuilder(decimal(value));
        for (int i = Long.toString(value / 100).length() - 3; i > 0; i -= 3) text.insert(i, '\u00a0');
        return text.append("\u00a0₽").toString();
    }

    LocalDate next(LocalDate from) { return active ? period.next(first, from) : null; }

    static final class Charge {
        final Renewal row;
        final LocalDate due;
        Charge(Renewal row, LocalDate due) { this.row = row; this.due = due; }
    }

    private static final Comparator<Charge> BY_DATE = Comparator.comparing((Charge c) -> c.due)
            .thenComparing(c -> c.row.name, String.CASE_INSENSITIVE_ORDER).thenComparing(c -> c.row.id);

    static List<Charge> upcoming(Collection<Renewal> rows, LocalDate today) {
        List<Charge> result = new ArrayList<>();
        for (Renewal r : rows) {
            LocalDate due = r.next(today);
            if (due != null && !due.minusDays(r.noticeDays).isAfter(today)) result.add(new Charge(r, due));
        }
        result.sort(BY_DATE);
        return result;
    }

    static final class Month {
        final List<Charge> charges = new ArrayList<>();
        final long[] days;
        final long total;
        Month(Collection<Renewal> rows, YearMonth month) {
            days = new long[month.lengthOfMonth()];
            long sum = 0;
            for (Renewal row : rows) {
                LocalDate due = row.next(month.atDay(1));
                while (due != null && month.equals(YearMonth.from(due))) {
                    charges.add(new Charge(row, due));
                    days[due.getDayOfMonth() - 1] += row.amount;
                    sum += row.amount;
                    due = row.next(due.plusDays(1));
                }
            }
            charges.sort(BY_DATE);
            total = sum;
        }
    }
}
