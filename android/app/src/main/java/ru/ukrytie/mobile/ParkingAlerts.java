package ru.ukrytie.mobile;

import android.Manifest;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.IOException;
import java.util.Collections;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;

/** Parking uses an independent, revocable grant. No session cookie or vault key is persisted. */
final class ParkingAlerts {
    static final String CHANNEL = "parking_signals";
    static final String OPEN = "ru.ukrytie.mobile.PARKING";
    static final String REPLY = "ru.ukrytie.mobile.PARKING_REPLY";
    static final int SERVICE_ID = 101;
    private static final String SERVICE = "parking_checker", KEY = "twin-parking-alerts-v1";
    private static final int JOB_ID = 0x554b02, SIGNAL_ID = 102, SIGN_IN_ID = 103, PROBE_ID = 104;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final ExecutorService changes = Executors.newSingleThreadExecutor();
    private static final AtomicBoolean polling = new AtomicBoolean();
    private static AlertSession current;
    private static long revision;
    private static long alertEpoch;
    private static boolean renewing;

    private static SharedPreferences prefs(Context ctx) {
        return ctx.getSharedPreferences("parking_alerts", Context.MODE_PRIVATE);
    }

    static void channels(Context ctx) {
        NotificationManager m = ctx.getSystemService(NotificationManager.class);
        NotificationChannel signals = new NotificationChannel(CHANNEL, "Парковка", NotificationManager.IMPORTANCE_HIGH);
        signals.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        m.createNotificationChannel(signals);
        NotificationChannel service = new NotificationChannel(SERVICE, "Ожидание сигналов с парковки",
                NotificationManager.IMPORTANCE_LOW);
        service.setShowBadge(false);
        m.createNotificationChannel(service);
    }

    static boolean available(Context ctx) {
        NotificationManager m = ctx.getSystemService(NotificationManager.class);
        NotificationChannel c = m.getNotificationChannel(CHANNEL);
        return (Build.VERSION.SDK_INT < 33 || ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                == PackageManager.PERMISSION_GRANTED) && m.areNotificationsEnabled()
                && (c == null || c.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static synchronized boolean enabled(Context ctx) { return prefs(ctx).contains("subscription"); }

    static synchronized AlertSession session(Context ctx) {
        if (current == null && enabled(ctx)) {
            try { current = AlertSession.decrypt(KEY, prefs(ctx).getString("subscription", null)); }
            catch (Exception unreadable) { clear(ctx); }
        }
        return current;
    }

    private static boolean belongs(Context ctx, AlertSession grant, ApiClient client) {
        return client.hasSession() && client.server.savedValue().equals(grant.server.savedValue())
                && client.ownerId().equals(prefs(ctx).getString("owner", ""));
    }

    static synchronized AlertSession forAccount(Context ctx, ApiClient client) {
        AlertSession grant = session(ctx);
        return grant != null && belongs(ctx, grant, client) ? grant : null;
    }

    static boolean preview(Context ctx) {
        try {
            channels(ctx);
            if (!available(ctx)) return false;
            Notification probe = new Notification.Builder(ctx, CHANNEL).setSmallIcon(R.drawable.ic_parking)
                    .setContentTitle("Твин · Проверка парковки")
                    .setContentText("Пробное уведомление. Отвечать не нужно.")
                    .setContentIntent(open(ctx)).setCategory(Notification.CATEGORY_MESSAGE)
                    .setVisibility(Notification.VISIBILITY_PRIVATE).setLocalOnly(true)
                    .setAutoCancel(true).setTimeoutAfter(20_000).build();
            ctx.getSystemService(NotificationManager.class).notify(PROBE_ID, probe);
            return true;
        } catch (RuntimeException unavailable) { return false; }
    }

    static synchronized void signedIn(Context ctx, ApiClient api) {
        ctx.getSystemService(NotificationManager.class).cancel(SIGN_IN_ID);
        AlertSession prior = session(ctx);
        if (prior == null) return;
        if (!belongs(ctx, prior, api) || !available(ctx)) { disable(ctx); return; }
        enable(ctx, api, error -> {
            if (!error.isEmpty()) feedback(ctx, error);
        });
    }

    static synchronized void enable(Context context, ApiClient client, Consumer<String> done) {
        Context ctx = context.getApplicationContext();
        channels(ctx);
        AlertSession prior = session(ctx);
        if (prior != null && !belongs(ctx, prior, client)) {
            disable(ctx);
            prior = null;
        }
        if (!client.hasSession() || !client.server.origin.startsWith("https://") || !available(ctx)) {
            done.accept("Разрешите уведомления в Android и проверьте подключение к Твину.");
            return;
        }
        final String owner = client.ownerId();
        final AlertSession previous = prior;
        final long turn = ++revision;
        renewing = previous != null;
        changes.execute(() -> {
            try {
                String token = client.parkingSubscribe(previous == null ? null : previous.token);
                AlertSession next = previous == null ? new AlertSession(client.server, token)
                        : new AlertSession(client.server, token, previous.generation);
                String blob;
                try { blob = next.encrypted(KEY); }
                catch (Exception denied) { revoke(next); throw denied; }
                MAIN.post(() -> {
                    synchronized (ParkingAlerts.class) {
                        if (turn != revision || !owner.equals(client.ownerId()) || FillAccount.current(ctx) != client) {
                            revoke(next);
                            if (turn == revision) clear(ctx);
                            done.accept("Аккаунт изменился. Включите уведомления заново.");
                            return;
                        }
                        renewing = false;
                        try {
                            if (!available(ctx) || !prefs(ctx).edit().putString("subscription",blob)
                                    .putString("owner",owner).commit()) throw new IOException();
                            ParkingPush.changingGrant(ctx);
                            current = next;
                            JobInfo job = new JobInfo.Builder(JOB_ID, new ComponentName(ctx, ParkingJob.class))
                                    .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                                    .setPeriodic(15 * 60 * 1000L).build();
                            if (ctx.getSystemService(JobScheduler.class).schedule(job) != JobScheduler.RESULT_SUCCESS)
                                throw new IOException();
                            onVisible(ctx);
                            done.accept("");
                        } catch (Exception error) {
                            clear(ctx);
                            revoke(next);
                            done.accept("Не удалось включить сигналы. Проверьте разрешение на уведомления.");
                        }
                    }
                });
            } catch (Exception error) {
                MAIN.post(() -> {
                    synchronized (ParkingAlerts.class) {
                        if (turn == revision) renewing = false;
                        done.accept("Не удалось подключить сигналы. Проверьте сеть и повторите попытку.");
                    }
                });
            }
        });
    }

    static void onVisible(Context ctx) {
        if (!enabled(ctx)) return;
        if (!available(ctx)) { disable(ctx); return; }
        if (ParkingPush.active(ctx)) {
            Context app = ctx.getApplicationContext();
            changes.execute(() -> {
                if (poll(app) < 0) ParkingJob.soon(app);
            });
            return;
        }
        if (!ParkingService.running) {
            try { ctx.startForegroundService(new Intent(ctx, ParkingService.class)); }
            catch (IllegalStateException | SecurityException unavailable) {
                // Android can restrict dataSync. The persisted periodic job remains scheduled.
            }
        }
    }

    private static void revoke(AlertSession old) {
        if (old == null) return;
        changes.execute(() -> {
            try { AlertTransport.parking(old, "unsubscribe", new JSONObject()); }
            catch (Exception offline) { /* Session revocation also invalidates the grant. */ }
        });
    }

    static synchronized void disable(Context ctx) {
        AlertSession old = session(ctx);
        clear(ctx);
        revoke(old);
    }

    private static void clear(Context ctx) {
        revision++;
        renewing = false;
        ParkingPush.disconnect(ctx);
        current = null;
        cancelSignals(ctx);
        ctx.getSystemService(NotificationManager.class).cancel(PROBE_ID);
        ctx.getSystemService(NotificationManager.class).cancel(SIGN_IN_ID);
        if (!prefs(ctx).edit().clear().commit()) {
            // If storage is full, an old encrypted grant must not survive sign-out.
            try {
                java.security.KeyStore store = java.security.KeyStore.getInstance("AndroidKeyStore");
                store.load(null);
                store.deleteEntry(KEY);
            } catch (Exception unavailable) { /* Remote grant revocation is independent. */ }
        }
        ctx.getSystemService(JobScheduler.class).cancel(JOB_ID);
        ctx.getSystemService(JobScheduler.class).cancel(ParkingJob.WAKE);
        ctx.stopService(new Intent(ctx, ParkingService.class));
    }

    private static Set<String> shown(Context ctx) {
        return new HashSet<>(prefs(ctx).getStringSet("seen", Collections.emptySet()));
    }

    static synchronized void cancelSignals(Context ctx) {
        alertEpoch++;
        NotificationManager m = ctx.getSystemService(NotificationManager.class);
        for (String id : shown(ctx)) m.cancel("park:" + id, SIGNAL_ID);
        prefs(ctx).edit().remove("seen").apply();
    }

    static synchronized void dismiss(Context ctx, String id) {
        alertEpoch++;
        ctx.getSystemService(NotificationManager.class).cancel("park:" + id, SIGNAL_ID);
        // Keep the ID until the next authoritative list to prevent an in-flight poll reposting it.
    }

    private static PendingIntent open(Context ctx) {
        Intent intent = new Intent(ctx, MainActivity.class).setAction(OPEN);
        return PendingIntent.getActivity(ctx, SERVICE_ID, intent, PendingIntent.FLAG_IMMUTABLE);
    }

    static Notification listener(Context ctx) {
        return new Notification.Builder(ctx, SERVICE).setSmallIcon(R.drawable.ic_parking)
                .setContentTitle("Твин · Парковка").setContentText("Ожидание сигналов с парковки")
                .setContentIntent(open(ctx)).setOngoing(true).setOnlyAlertOnce(true)
                .setShowWhen(false).setLocalOnly(true).build();
    }

    private static void post(Context ctx, AlertSession owner, Parking.Signal signal) {
        Notification safe = new Notification.Builder(ctx, CHANNEL).setSmallIcon(R.drawable.ic_parking)
                .setContentTitle("Сигнал с парковки").build();
        Notification.Builder n = new Notification.Builder(ctx, CHANNEL).setSmallIcon(R.drawable.ic_parking)
                .setContentTitle("Твин · Парковка").setContentText(signal.reason.title)
                .setStyle(new Notification.BigTextStyle().bigText(signal.reason.title))
                .setCategory(Notification.CATEGORY_MESSAGE).setContentIntent(open(ctx))
                .setPublicVersion(safe).setVisibility(Notification.VISIBILITY_PRIVATE).setLocalOnly(true)
                .setOnlyAlertOnce(true).setAutoCancel(true).setWhen(signal.created * 1000L)
                .setTimeoutAfter(signal.remaining * 1000L);
        if (Build.VERSION.SDK_INT >= 29) n.setAllowSystemGeneratedContextualActions(false);
        for (int i = 0; i < 2; i++) {
            Uri data = new Uri.Builder().scheme("twin-parking").authority("reply")
                    .appendPath(owner.generation).appendPath(signal.id).appendPath(String.valueOf(i)).build();
            Intent choice = new Intent(ctx, ParkingReplyReceiver.class).setAction(REPLY).setData(data);
            PendingIntent action = PendingIntent.getBroadcast(ctx, 0, choice, PendingIntent.FLAG_IMMUTABLE);
            Notification.Action.Builder button = new Notification.Action.Builder(null, signal.reason.action(i), action);
            if (Build.VERSION.SDK_INT >= 31) button.setAuthenticationRequired(true);
            n.addAction(button.build());
        }
        ctx.getSystemService(NotificationManager.class).notify("park:" + signal.id, SIGNAL_ID, n.build());
    }

    // Return the delay before the next check, zero when disabled and negative on a transient error.
    static int poll(Context ctx) {
        if (!polling.compareAndSet(false,true)) return -1;
        AlertSession owner;
        long snapshot, pushRevision;
        synchronized (ParkingAlerts.class) {
            owner = session(ctx);
            snapshot = alertEpoch;
            pushRevision = ParkingPush.revision();
        }
        try {
            if (owner == null) return 0;
            if (!available(ctx)) { disable(ctx); return 0; }
            JSONObject feed = AlertTransport.parking(owner,"events",null);
            Map<String, Parking.Signal> items = ParkingData.signals(feed,true);
            synchronized (ParkingAlerts.class) {
                if (owner != session(ctx) || snapshot != alertEpoch) return enabled(ctx) ? -1 : 0;
                Set<String> old = shown(ctx);
                for (String id : old) if (!items.containsKey(id)) dismiss(ctx,id);
                for (Parking.Signal signal : items.values()) if (!old.contains(signal.id)) post(ctx,owner,signal);
                if (!old.equals(items.keySet()))
                    prefs(ctx).edit().putStringSet("seen",new HashSet<>(items.keySet())).apply();
            }
            ParkingPush.updated(ctx,owner,feed,pushRevision);
            return feed.optBoolean("live") ? 8 : 40;
        } catch (AlertTransport.Status error) {
            if (expired(ctx, owner, error.value)) return 0;
            return -1;
        } catch (Exception offline) { return -1; }
        finally { polling.set(false); }
    }

    private static synchronized boolean expired(Context ctx, AlertSession grant, int status) {
        if ((status != 401 && status != 403) || renewing || grant != session(ctx)) return false;
        clear(ctx);
        // A parked car can stay out longer than the login session. Make the interruption visible.
        if (available(ctx)) {
            String how = "Войдите в Твин и включите сигналы заново.";
            Notification notice = new Notification.Builder(ctx, CHANNEL).setSmallIcon(R.drawable.ic_parking)
                    .setContentTitle("Уведомления о парковке приостановлены")
                    .setContentText(how).setStyle(new Notification.BigTextStyle().bigText(how))
                    .setContentIntent(open(ctx)).setAutoCancel(true).setLocalOnly(true)
                    .setVisibility(Notification.VISIBILITY_PRIVATE).build();
            try { ctx.getSystemService(NotificationManager.class).notify(SIGN_IN_ID, notice); }
            catch (SecurityException ignored) { /* Permission changed during cleanup. */ }
        }
        return true;
    }

    static void reply(Context ctx, String generation, String id, String answer) {
        AlertSession owner = session(ctx);
        if (owner == null || !Parking.validAction(owner.generation,generation,id,answer) ||
                !shown(ctx).contains(id) || !available(ctx)) return;
        if (ctx.getSystemService(KeyguardManager.class).isKeyguardLocked()) {
            feedback(ctx,"Разблокируйте телефон, чтобы ответить.");
            return;
        }
        try {
            JSONObject result = AlertTransport.parking(owner,id + "/reply",new JSONObject().put("answer",Integer.parseInt(answer)));
            if (!result.getBoolean("ok")) throw new IOException();
            synchronized (ParkingAlerts.class) {
                if (session(ctx) != owner) return;
                dismiss(ctx,id);
                feedback(ctx,"Ответ отправлен");
            }
        } catch (AlertTransport.Status error) {
            if (expired(ctx,owner,error.value)) feedback(ctx,"Войдите в Твин и включите сигналы заново.");
            else if (error.value == 404 || error.value == 409 || error.value == 410) {
                dismiss(ctx,id);
                feedback(ctx,"На сигнал уже ответили или диалог завершён.");
            } else feedback(ctx,"Повторите ответ через несколько секунд.");
        } catch (Exception offline) {
            feedback(ctx,"Ответ не подтверждён. Проверьте сеть и повторите нажатие.");
        }
    }

    private static void feedback(Context ctx, String text) {
        MAIN.post(() -> Toast.makeText(ctx.getApplicationContext(),text,Toast.LENGTH_SHORT).show());
    }
}
