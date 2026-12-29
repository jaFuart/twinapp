package ru.ukrytie.mobile;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Mail stays in memory. Application events only contain facts extracted on this phone. */
final class OrderFeed {
    enum Filter {
        ALL("Все"), UNREAD("Непрочитанные"), ORDER("Заказы"), DELIVERY("Доставки"),
        RECEIPT("Чеки"), APP("Приложения"), MAIL("Письма"), UNASSIGNED("Без карточки");
        final String label;
        Filter(String label) { this.label = label; }
    }

    static final class Letter {
        final String id, card, subject, sender;
        final boolean read;
        final long when;
        final OrderParser.Fact fact;
        Letter(String id, String card, String subject, String sender, boolean read, long when) {
            this.id = id;
            this.card = card;
            this.subject = subject;
            this.sender = sender;
            this.read = read;
            this.when = when;
            this.fact = OrderParser.parse(subject, "");
        }
    }

    static final class Row {
        final String card, label;
        final OrderParser.Fact fact;
        OrderHistory.Event event;
        Letter mail;
        String app = "";
        long when;

        Row(String card, String label, OrderParser.Fact fact, long when) {
            this.card = card;
            this.label = label;
            this.fact = fact;
            this.when = when;
        }
        String title() { return event == null ? mail.subject : event.fact.title(); }
        boolean unread() { return (event != null && !event.read) || (mail != null && !mail.read); }
        String amount() {
            if (event != null && !event.fact.amount.isEmpty()) return event.fact.amount;
            return mail != null && mail.fact != null ? mail.fact.amount : "";
        }

        boolean matches(Filter filter, String query) {
            switch (filter) {
                case UNREAD: if (!unread()) return false; break;
                case APP: if (event == null) return false; break;
                case MAIL: if (mail == null) return false; break;
                case UNASSIGNED: if (!card.isEmpty()) return false; break;
                case ALL: break;
                default: if (fact == null || !filter.name().equals(fact.status.type.name())) return false;
            }
            if (query.isEmpty()) return true;
            String words = label + " " + app + " " + (fact == null ? "" : fact.title() + " " + amount())
                    + (mail == null ? "" : " " + mail.subject + " " + mail.sender);
            String text = OrderParser.normalize(words);
            for (String part : query.split(" ")) if (!text.contains(part)) return false;
            return true;
        }
    }

    private static String key(String card, OrderParser.Fact fact) {
        if (card.isEmpty() || fact == null || fact.number.isEmpty()) return "";
        return card + "/" + fact.number + "/" + fact.status.name();
    }

    private static Row matching(List<Row> candidates, Letter letter) {
        if (candidates == null) return null;
        Row match = null;
        int best = 0;
        for (Row row : candidates) {
            if (row.mail != null || Math.abs(row.when - letter.when) >= 2 * OrderHistory.DAY) continue;
            boolean priced = !row.fact.amount.isEmpty() && !letter.fact.amount.isEmpty();
            if (priced && !OrderParser.samePrice(row.fact.amount, letter.fact.amount)) continue;
            int score = priced ? 2 : 1;
            if (score > best) {
                best = score;
                match = row;
            } else if (score == best) {
                // Two shops or two partial receipts can share an order number. Do not guess.
                match = null;
            }
        }
        return match;
    }

    static List<Row> build(OrderHistory history, List<Letter> letters, Map<String, String> cards,
                           Map<String, String> apps, String scope) {
        List<Row> result = new ArrayList<>();
        Map<String, List<Row>> local = new HashMap<>();
        for (OrderHistory.Event e : history.events) {
            if (!scope.isEmpty() && !scope.equals(e.card)) continue;
            OrderHistory.Source source = history.sources.get(e.pkg);
            if (source == null || (e.card.isEmpty() ? !cards.keySet().containsAll(source.cards)
                    : !cards.containsKey(e.card))) continue;
            Row row = new Row(e.card, cards.getOrDefault(e.card, "Без карточки"), e.fact, e.when);
            row.app = apps.getOrDefault(e.pkg, e.pkg);
            row.event = e;
            String key = key(e.card, e.fact);
            if (!key.isEmpty()) local.computeIfAbsent(key, ignored -> new ArrayList<>()).add(row);
            result.add(row);
        }
        for (Letter letter : letters) {
            if (!cards.containsKey(letter.card) || (!scope.isEmpty() && !scope.equals(letter.card))) continue;
            Row row = matching(local.get(key(letter.card, letter.fact)), letter);
            if (row != null) {
                row.mail = letter;
                row.when = Math.max(row.when, letter.when);
            } else {
                Row next = new Row(letter.card, cards.get(letter.card), letter.fact, letter.when);
                next.mail = letter;
                result.add(next);
            }
        }
        result.sort((a, b) -> Long.compare(b.when, a.when));
        return result;
    }

    static List<Row> filter(List<Row> rows, Filter filter, String search) {
        List<Row> result = new ArrayList<>();
        String query = OrderParser.normalize(search);
        for (Row row : rows) if (row.matches(filter, query)) result.add(row);
        return result;
    }
}
