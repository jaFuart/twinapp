package ru.ukrytie.mobile;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Private offline reminder state. No names, amounts, payment details, mask IDs or credentials. */
final class RenewalAgenda {
    static final int HORIZON = 90;
    private static final int FORMAT = 1;
    final LocalDate synced;
    private final Map<String, Rule> rules = new LinkedHashMap<>();

    private static final class Rule {
        final String id;
        final LocalDate first;
        final Renewal.Period period;
        final int lead;
        LocalDate delivered;
        Rule(String id, LocalDate first, Renewal.Period period, int lead, LocalDate delivered) {
            this.id = id;
            this.first = first;
            this.period = period;
            this.lead = lead;
            this.delivered = delivered;
        }
    }

    private RenewalAgenda(LocalDate synced) { this.synced = synced; }

    static RenewalAgenda refresh(Collection<Renewal> rows, LocalDate today, RenewalAgenda old) {
        RenewalAgenda next = new RenewalAgenda(today);
        for (Renewal r : rows) {
            if (r.next(today) == null) continue;
            Rule previous = old == null ? null : old.rules.get(r.id);
            boolean sameDates = previous != null && previous.first.equals(r.first) && previous.period == r.period;
            next.rules.put(r.id, new Rule(r.id, r.first, r.period, r.noticeDays,
                    sameDates ? previous.delivered : null));
        }
        return next;
    }

    boolean supersedes(RenewalAgenda previous) {
        if (previous == null) return false;
        for (Rule old : previous.rules.values()) {
            if (old.delivered == null) continue;
            Rule current = rules.get(old.id);
            if (current == null || !old.delivered.equals(current.delivered)) return true;
        }
        return false;
    }

    static final class Batch {
        private final List<Rule> ready = new ArrayList<>();
        private final List<LocalDate> dates = new ArrayList<>();
        long nextMillis = Long.MAX_VALUE;
        LocalDate earliest;
        int count() { return ready.size(); }
        void acknowledge() {
            for (int i = 0; i < ready.size(); i++) ready.get(i).delivered = dates.get(i);
        }
    }

    Batch plan(ZonedDateTime now) {
        LocalDate today = now.toLocalDate();
        LocalDate end = synced.plusDays(HORIZON);
        Batch batch = new Batch();
        if (today.isAfter(end) || today.isBefore(synced.minusDays(1))) return batch;
        for (Rule rule : rules.values()) {
            LocalDate due = rule.period.next(rule.first, today);
            if (due == null) continue;
            if (rule.delivered != null && !due.isAfter(rule.delivered))
                due = rule.period.next(rule.first, rule.delivered.plusDays(1));
            if (due == null) continue;
            // Do not announce a second weekly charge before the one currently shown has passed.
            LocalDate on = due.minusDays(rule.lead);
            if (rule.delivered != null && !on.isAfter(rule.delivered)) on = rule.delivered.plusDays(1);
            if (on.isAfter(end)) continue;
            ZonedDateTime time = on.atTime(9, 0).atZone(now.getZone());
            if (time.isAfter(now)) {
                batch.nextMillis = Math.min(batch.nextMillis, time.toInstant().toEpochMilli());
            } else {
                batch.ready.add(rule);
                batch.dates.add(due);
                if (batch.earliest == null || due.isBefore(batch.earliest)) batch.earliest = due;
            }
        }
        return batch;
    }

    byte[] encode() throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (DataOutputStream out = new DataOutputStream(bytes)) {
            out.writeInt(FORMAT);
            out.writeLong(synced.toEpochDay());
            out.writeInt(rules.size());
            for (Rule rule : rules.values()) {
                out.writeUTF(rule.id);
                out.writeLong(rule.first.toEpochDay());
                out.writeUTF(rule.period.wire());
                out.writeInt(rule.lead);
                out.writeLong(rule.delivered == null ? Long.MIN_VALUE : rule.delivered.toEpochDay());
            }
        }
        return bytes.toByteArray();
    }

    static RenewalAgenda decode(byte[] raw) throws IOException {
        try (DataInputStream in = new DataInputStream(new ByteArrayInputStream(raw))) {
            if (in.readInt() != FORMAT) throw new IOException();
            RenewalAgenda agenda = new RenewalAgenda(LocalDate.ofEpochDay(in.readLong()));
            int count = in.readInt();
            if (count < 0 || count > 200) throw new IOException();
            for (int i = 0; i < count; i++) {
                String id = in.readUTF();
                LocalDate first = LocalDate.ofEpochDay(in.readLong());
                Renewal.Period period = Renewal.Period.valueOf(in.readUTF().toUpperCase(java.util.Locale.ROOT));
                int lead = in.readInt();
                long delivered = in.readLong();
                if (lead < 0 || lead > 30 || !Renewal.validId(id) || agenda.rules.containsKey(id)
                        || first.getYear() < 2000 || first.getYear() > 2199) throw new IOException();
                agenda.rules.put(id, new Rule(id, first, period, lead,
                        delivered == Long.MIN_VALUE ? null : LocalDate.ofEpochDay(delivered)));
            }
            if (in.read() != -1) throw new IOException();
            return agenda;
        } catch (IllegalArgumentException | DateTimeException invalid) { throw new IOException(invalid); }
    }
}
