package ru.ukrytie.mobile;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import javax.crypto.SecretKey;

/** Account-bound local archive. No notification text, email, credentials or intent objects. */
final class OrderArchive {
    static String scope(String connection, String owner) {
        return LocalArchive.scope("orders-v1-", connection, owner);
    }

    static byte[] seal(OrderHistory value, SecretKey key, String scope) throws GeneralSecurityException, IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        try (DataOutputStream out = new DataOutputStream(buffer)) {
            out.writeBoolean(value.enabled);
            out.writeLong(value.started);
            out.writeInt(value.sources.size());
            for (OrderHistory.Source source : value.sources.values()) {
                out.writeUTF(source.pkg);
                out.writeUTF(source.cert);
                out.writeLong(source.since);
                out.writeInt(source.cards.size());
                for (String id : source.cards) out.writeUTF(id);
            }
            out.writeInt(value.events.size());
            for (OrderHistory.Event e : value.events) {
                out.writeUTF(e.id);
                out.writeUTF(e.pkg);
                out.writeUTF(e.card);
                out.writeUTF(e.fact.status.name());
                out.writeUTF(e.fact.number);
                out.writeUTF(e.fact.amount);
                out.writeLong(e.when);
                out.writeInt(e.notification);
                out.writeBoolean(e.read);
            }
        }
        return LocalArchive.seal(buffer.toByteArray(), key, scope);
    }

    static OrderHistory open(byte[] data, SecretKey key, String scope) throws GeneralSecurityException, IOException {
        byte[] clear = LocalArchive.open(data, key, scope);
        try (DataInputStream in = new DataInputStream(new ByteArrayInputStream(clear))) {
            OrderHistory result = new OrderHistory();
            result.enabled = in.readBoolean();
            result.started = in.readLong();
            for (int i = count(in, 1000); i > 0; i--) {
                String pkg = in.readUTF(), cert = in.readUTF();
                long since = in.readLong();
                List<String> ids = new ArrayList<>();
                for (int j = count(in, 10000); j > 0; j--) ids.add(in.readUTF());
                result.link(new OrderHistory.Source(pkg, cert, ids, since));
            }
            for (int i = count(in, OrderHistory.CAPACITY); i > 0; i--) {
                String id = in.readUTF(), pkg = in.readUTF(), card = in.readUTF();
                OrderHistory.Source source = result.sources.get(pkg);
                if (source == null || (!card.isEmpty() && !source.cards.contains(card))) throw new IOException();
                OrderParser.Fact fact = new OrderParser.Fact(OrderParser.Status.valueOf(in.readUTF()), in.readUTF(), in.readUTF());
                result.events.add(new OrderHistory.Event(id, pkg, card, fact, in.readLong(), in.readInt(), in.readBoolean()));
            }
            if (in.read() != -1) throw new IOException();
            return result;
        } catch (IllegalArgumentException invalid) {
            throw new IOException(invalid);
        } finally {
            Arrays.fill(clear, (byte) 0);
        }
    }

    private static int count(DataInputStream in, int max) throws IOException {
        int count = in.readInt();
        if (count < 0 || count > max) throw new IOException();
        return count;
    }
}
