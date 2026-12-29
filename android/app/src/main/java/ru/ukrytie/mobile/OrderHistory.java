package ru.ukrytie.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/** A single account on a single installation. Values are immutable across UI snapshots. */
final class OrderHistory {
    static final int CAPACITY = 300;
    static final long DAY = 86_400_000L;
    static final long LIFETIME = 30 * DAY;
    private static final long REPOST_WINDOW = 10 * 60_000L;

    static final class Source {
        final String pkg, cert;
        final List<String> cards;
        final long since;

        Source(String pkg, String cert, List<String> ids, long since) {
            if (pkg.isEmpty() || cert.length() != 64 || ids.isEmpty() || ids.contains("")) throw new IllegalArgumentException();
            this.pkg = pkg;
            this.cert = cert;
            this.cards = Collections.unmodifiableList(new ArrayList<>(new LinkedHashSet<>(ids)));
            this.since = since;
        }

        boolean accepts(String signer, long posted) {
            return cert.equals(signer) && posted >= since;
        }
    }

    static final class Event {
        final String id, pkg, card;
        final OrderParser.Fact fact;
        final long when;
        final int notification;
        final boolean read;

        Event(String id, String pkg, String card, OrderParser.Fact fact, long when, int notification, boolean read) {
            this.id = id;
            this.pkg = pkg;
            this.card = card;
            this.fact = fact;
            this.when = when;
            this.notification = notification;
            this.read = read;
        }

        Event with(String assigned, boolean seen) {
            return new Event(id, pkg, assigned, fact, when, notification, seen);
        }
    }

    final Map<String, Source> sources = new LinkedHashMap<>();
    final List<Event> events = new ArrayList<>();
    boolean enabled;
    long started;

    OrderHistory() {}

    OrderHistory(OrderHistory old) {
        sources.putAll(old.sources);
        events.addAll(old.events);
        enabled = old.enabled;
        started = old.started;
    }

    void collect(boolean value, long now) {
        enabled = value && !sources.isEmpty();
        started = now;
    }

    void link(Source source) {
        Source prior = sources.put(source.pkg, source);
        if (prior == null) return;
        // Never relabel another account's history when the selected accounts change.
        events.removeIf(e -> e.pkg.equals(source.pkg) && (!source.cert.equals(prior.cert)
                || (e.card.isEmpty() ? !source.cards.containsAll(prior.cards) : !source.cards.contains(e.card))));
    }

    void unlink(String pkg) {
        sources.remove(pkg);
        events.removeIf(e -> e.pkg.equals(pkg));
        if (sources.isEmpty()) enabled = false;
    }

    boolean canReceive(String pkg, String cert, long posted) {
        Source source = sources.get(pkg);
        return enabled && posted >= started && source != null && source.accepts(cert, posted);
    }

    boolean add(String pkg, String cert, int notification, OrderParser.Fact fact, long when) {
        if (fact == null || !canReceive(pkg, cert, when)) return false;
        Source source = sources.get(pkg);
        String assigned = source.cards.size() == 1 ? source.cards.get(0) : "";
        for (Event old : events) {
            if (!old.pkg.equals(pkg) || !fact.number.equals(old.fact.number)) continue;
            long delta = Math.abs(when - old.when);
            boolean numbered = !fact.number.isEmpty();
            if (numbered && assigned.isEmpty() && source.cards.contains(old.card)) assigned = old.card;
            if (fact.status != old.fact.status || !OrderParser.samePrice(fact.amount, old.fact.amount)) continue;
            if (numbered || (notification == old.notification && delta <= REPOST_WINDOW)) return false;
        }
        events.add(0, new Event(UUID.randomUUID().toString(), pkg, assigned, fact, when, notification, false));
        trim(when);
        return true;
    }

    boolean trim(long now) {
        int before = events.size();
        events.removeIf(e -> e.when < now - LIFETIME);
        if (events.size() > CAPACITY) events.subList(CAPACITY, events.size()).clear();
        return before != events.size();
    }

    Event find(String id) {
        for (Event event : events) if (event.id.equals(id)) return event;
        return null;
    }

    boolean assign(String eventId, String card) {
        Event selected = find(eventId);
        if (selected == null || !sources.get(selected.pkg).cards.contains(card)) return false;
        for (int i = 0; i < events.size(); i++) {
            Event row = events.get(i);
            if (row.id.equals(eventId) || (!selected.fact.number.isEmpty() && row.pkg.equals(selected.pkg)
                    && row.fact.number.equals(selected.fact.number))) events.set(i, row.with(card, row.read));
        }
        return true;
    }

    boolean markRead(String id) {
        Event event = find(id);
        if (event == null || event.read) return false;
        events.set(events.indexOf(event), event.with(event.card, true));
        return true;
    }

    // A mail subject is not proof of ownership. It can suggest a choice, never assign a card.
    String suggestedCard(Event event, Iterable<OrderFeed.Letter> letters) {
        Source source = sources.get(event.pkg);
        if (source == null || !event.card.isEmpty() || event.fact.number.isEmpty()) return "";
        Set<String> matches = new LinkedHashSet<>();
        for (OrderFeed.Letter mail : letters) {
            if (mail.fact != null && mail.fact.number.equals(event.fact.number)
                    && source.cards.contains(mail.card) && Math.abs(event.when - mail.when) <= LIFETIME)
                matches.add(mail.card);
        }
        return matches.size() == 1 ? matches.iterator().next() : "";
    }
}
