package ru.ukrytie.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;

import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;
import java.util.function.Supplier;


/** Serializes local edits and incoming notifications. Only the foreground UI has an API session. */
final class OrderStore {
    private static final String KEY = "twin-shopping-events-v1";
    private static final ExecutorService serial = Executors.newSingleThreadExecutor();
    private static final Handler main = new Handler(Looper.getMainLooper());
    private static volatile long epoch;
    private static String cachedOwner;
    // Published snapshots are never modified in place.
    private static volatile OrderHistory cache;
    private static final AtomicInteger pending = new AtomicInteger();
    private static Runnable onChange;

    private static SharedPreferences file(Context context) {
        return context.getSharedPreferences("local_orders", Context.MODE_PRIVATE);
    }

    private static String owner(Context context) {
        return file(context).getString("active", "");
    }

    static synchronized void bind(Context context, ApiClient client) {
        String identity = client.ownerId();
        if (identity.isEmpty()) return;
        String id = OrderArchive.scope(client.server.savedValue(), identity);
        if (!id.equals(owner(context))) {
            epoch++;
            file(context).edit().putString("active", id).apply();
            serial.execute(OrderStore::discardCache);
        }
    }

    static synchronized void signedOut(Context context) {
        epoch++;
        file(context).edit().remove("active").apply();
        serial.execute(OrderStore::discardCache);
    }

    static boolean belongs(Context context, ApiClient client) {
        String id = client.ownerId();
        return !id.isEmpty() && OrderArchive.scope(client.server.savedValue(), id).equals(owner(context));
    }

    private static void discardCache() {
        cache = null;
        cachedOwner = null;
    }

    static void observe(Runnable listener) { onChange = listener; }
    static void removeObserver(Runnable listener) { if (onChange == listener) onChange = null; }
    static void changed() {
        main.post(() -> { if (onChange != null) onChange.run(); });
    }

    private static OrderHistory load(Context app, String id) throws Exception {
        if (cache == null || !id.equals(cachedOwner)) {
            String data = file(app).getString(id, null);
            cache = data == null ? new OrderHistory() : OrderArchive.open(Base64.decode(data, Base64.NO_WRAP), DeviceKeys.get(KEY, false), id);
            cachedOwner = id;
        }
        return cache;
    }

    private static void save(Context app, String id, OrderHistory updated) throws Exception {
        SharedPreferences.Editor editor = file(app).edit();
        if (updated.sources.isEmpty()) editor.remove(id);
        else editor.putString(id, Base64.encodeToString(OrderArchive.seal(updated, DeviceKeys.get(KEY, true), id), Base64.NO_WRAP));
        if (!editor.commit()) throw new IOException();
        cachedOwner = id;
        cache = updated;
    }

    // Only the serial queue mutates the canonical copy. Never replace it with a stale UI snapshot.
    static void update(Context context, ApiClient client, Consumer<OrderHistory> edit, Consumer<OrderHistory> done) {
        Context app = context.getApplicationContext();
        long token = epoch;
        String id = owner(app);
        if (!belongs(app, client)) { done.accept(null); return; }
        serial.execute(() -> {
            if (epoch != token || !id.equals(owner(app))) return;
            try {
                OrderHistory next = new OrderHistory(load(app, id));
                boolean changed = next.trim(System.currentTimeMillis());
                if (edit != null) edit.accept(next);
                if (epoch != token || !id.equals(owner(app))) return;
                if (edit != null || changed) save(app, id, next);
                main.post(() -> {
                    if (epoch == token && belongs(app, client)) done.accept(new OrderHistory(next));
                });
            } catch (Exception unavailable) {
                main.post(() -> { if (epoch == token) done.accept(null); });
            }
        });
    }

    static void reset(Context context, ApiClient client, Runnable done) {
        Context app = context.getApplicationContext();
        if (!belongs(app, client)) return;
        String id = owner(app);
        long token = epoch;
        serial.execute(() -> {
            if (token != epoch) return;
            discardCache();
            file(app).edit().remove(id).apply();
            main.post(() -> { if (token == epoch) done.run(); });
        });
    }

    static void receive(Context app, String pkg, long when, int notification, Supplier<OrderParser.Fact> extract) {
        OrderHistory known = cache;
        if (known != null && (!known.enabled || !known.sources.containsKey(pkg))) return;
        long token = epoch;
        String id = owner(app);
        if (id.isEmpty()) return;
        // Bound the number of deferred notification objects even during a cold start or a burst.
        if (pending.incrementAndGet() > 32) { pending.decrementAndGet(); return; }
        serial.execute(() -> {
            try {
                if (epoch != token || !id.equals(owner(app)) || !OrderListener.connected()) return;
                OrderHistory current = load(app, id);
                if (!current.enabled || !current.sources.containsKey(pkg)) return;
                String cert = FillTarget.signer(app, pkg);
                if (!current.canReceive(pkg, cert, when) || !OrderListener.granted(app)) return;
                String label = new FillTarget(pkg, cert).applicationLabel(app);
                if (!OrderParser.allowedSource(pkg, label)) return;
                OrderParser.Fact fact = extract.get();
                if (fact == null || epoch != token || !OrderListener.connected()) return;
                OrderHistory next = new OrderHistory(current);
                next.trim(System.currentTimeMillis());
                if (!next.add(pkg, cert, notification, fact, when)) return;
                if (token != epoch || !id.equals(owner(app)) || !OrderListener.granted(app)) return;
                save(app, id, next);
                changed();
            } catch (Exception unavailable) {
                // A malformed notification or unavailable Keystore must not expose content or break mail.
            } finally {
                pending.decrementAndGet();
            }
        });
    }

    private OrderStore() {}
}
