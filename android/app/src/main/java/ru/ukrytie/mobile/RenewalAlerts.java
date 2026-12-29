package ru.ukrytie.mobile;

import android.Manifest;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;

import java.io.IOException;
import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Opt-in calendar only. The receiver can work offline, without opening a session. */
final class RenewalAlerts {
    static final String OPEN = "ru.ukrytie.mobile.RENEWALS";
    static final String TRIGGER = "ru.ukrytie.mobile.RENEWAL_ALARM";
    static final String CHANNEL = "renewal_alerts";
    private static final String KEY = "twin-renewals-v1";
    private static final int NOTICE = 121;
    private static final ExecutorService serial = Executors.newSingleThreadExecutor();
    private static final Handler main = new Handler(Looper.getMainLooper());
    private static long epoch;
    private static String foregroundOwner = "";

    private static SharedPreferences file(Context ctx) {
        return ctx.getSharedPreferences("renewal_alerts", Context.MODE_PRIVATE);
    }

    private static String owner(ApiClient api) {
        String id = api.ownerId();
        return id.isEmpty() ? "" : LocalArchive.scope("renewal-v1-", api.server.savedValue(), id);
    }

    static synchronized void bind(Context ctx, ApiClient api) {
        String id = owner(api);
        if (id.isEmpty()) return;
        String old = file(ctx).getString("owner", "");
        if ((!old.isEmpty() && !old.equals(id)) || (!foregroundOwner.isEmpty() && !foregroundOwner.equals(id)))
            clear(ctx);
        foregroundOwner = id;
    }

    static synchronized void expired(Context ctx, ApiClient api, String account) {
        if (account.isEmpty() || api.hasSession()) return;
        String id = LocalArchive.scope("renewal-v1-", api.server.savedValue(), account);
        if (id.equals(foregroundOwner)) clear(ctx);
    }

    static boolean enabled(Context ctx) { return file(ctx).contains("owner"); }

    static boolean canShow(Context ctx) {
        NotificationManager manager = ctx.getSystemService(NotificationManager.class);
        NotificationChannel channel = manager.getNotificationChannel(CHANNEL);
        return (Build.VERSION.SDK_INT < 33 || ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                == PackageManager.PERMISSION_GRANTED) && manager.areNotificationsEnabled()
                && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static void channel(Context ctx) {
        NotificationChannel channel = new NotificationChannel(CHANNEL, "Подписки", NotificationManager.IMPORTANCE_DEFAULT);
        channel.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        channel.setDescription("Напоминания об ожидаемых платежах");
        ctx.getSystemService(NotificationManager.class).createNotificationChannel(channel);
    }

    private static PendingIntent alarm(Context ctx) {
        return PendingIntent.getBroadcast(ctx, NOTICE, new Intent(ctx, RenewalReceiver.class).setAction(TRIGGER),
                PendingIntent.FLAG_IMMUTABLE);
    }

    private static void cancel(Context ctx) {
        ctx.getSystemService(AlarmManager.class).cancel(alarm(ctx));
        ctx.getSystemService(NotificationManager.class).cancel(NOTICE);
    }

    static synchronized void clear(Context ctx) {
        foregroundOwner = "";
        disable(ctx);
    }

    static synchronized void disable(Context ctx) {
        epoch++;
        file(ctx).edit().clear().apply();
        cancel(ctx);
    }

    static synchronized void update(Context context, ApiClient api, List<Renewal> rows, boolean enable,
                                    Consumer<Boolean> result) {
        Context ctx = context.getApplicationContext();
        String id = owner(api);
        if (id.isEmpty() || !id.equals(foregroundOwner) || (!enable && !id.equals(file(ctx).getString("owner", "")))) {
            if (result != null) main.post(() -> result.accept(false));
            return;
        }
        long token = epoch;
        ArrayList<Renewal> copy = new ArrayList<>(rows);
        serial.execute(() -> {
            boolean ok = process(ctx, id, token, copy);
            if (result != null) main.post(() -> result.accept(ok));
        });
    }

    static synchronized void wake(Context context, Runnable done) {
        Context app = context.getApplicationContext();
        String id = file(app).getString("owner", "");
        long token = epoch;
        serial.execute(() -> {
            try { if (!id.isEmpty()) process(app, id, token, null); }
            finally { done.run(); }
        });
    }

    private static RenewalAgenda read(String data, String owner) throws Exception {
        byte[] raw = LocalArchive.open(Base64.decode(data, Base64.NO_WRAP), DeviceKeys.get(KEY, false), owner);
        try { return RenewalAgenda.decode(raw); }
        finally { Arrays.fill(raw, (byte) 0); }
    }

    private static String encrypted(RenewalAgenda plan, String owner) throws Exception {
        byte[] raw = plan.encode();
        try { return Base64.encodeToString(LocalArchive.seal(raw, DeviceKeys.get(KEY, true), owner), Base64.NO_WRAP); }
        finally { Arrays.fill(raw, (byte) 0); }
    }

    private static boolean process(Context ctx, String id, long token, List<Renewal> rows) {
        try {
            SharedPreferences p = file(ctx);
            String data;
            synchronized (RenewalAlerts.class) {
                if (epoch != token) return false;
                data = id.equals(p.getString("owner", "")) ? p.getString("agenda", null) : null;
            }
            if (rows == null && data == null) return false;
            channel(ctx);
            RenewalAgenda previous = data == null ? null : read(data, id);
            ZonedDateTime now = ZonedDateTime.now();
            RenewalAgenda agenda = rows == null ? previous : RenewalAgenda.refresh(rows, now.toLocalDate(), previous);
            if (agenda == null) return false;
            boolean dismiss = rows != null && agenda.supersedes(previous);
            RenewalAgenda.Batch batch = agenda.plan(now);
            int count = batch.count();
            LocalDate first = batch.earliest;
            if (count > 0) {
                batch.acknowledge();
                batch = agenda.plan(now);
            }
            String sealed = encrypted(agenda, id);
            synchronized (RenewalAlerts.class) {
                if (epoch != token) return false;
                if (!canShow(ctx)) { disable(ctx); return false; }
                if (!p.edit().putString("owner", id).putString("agenda", sealed).commit()) throw new IOException();
                AlarmManager alarms = ctx.getSystemService(AlarmManager.class);
                if (batch.nextMillis == Long.MAX_VALUE) alarms.cancel(alarm(ctx));
                else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, batch.nextMillis, alarm(ctx));
                if (dismiss) ctx.getSystemService(NotificationManager.class).cancel(NOTICE);
                if (count > 0) post(ctx, count, first, now.toLocalDate());
                return true;
            }
        } catch (Exception unavailable) {
            synchronized (RenewalAlerts.class) { if (epoch == token) disable(ctx); }
            return false;
        }
    }

    private static void post(Context ctx, int count, LocalDate first, LocalDate today) {
        String when = first.equals(today) ? "сегодня" : first.equals(today.plusDays(1)) ? "завтра"
                : Renewal.SHORT.format(first);
        String text = count == 1 ? "Платёж по плану " + when + ". Откройте календарь, чтобы сверить сумму."
                : "Платежей по плану · " + count + ". Ближайший " + when + ".";
        PendingIntent open = PendingIntent.getActivity(ctx, NOTICE, new Intent(ctx, MainActivity.class)
                .setAction(OPEN).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = new Notification.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_calendar).setContentTitle("Твин · Подписки")
                .setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text))
                .setContentIntent(open).setCategory(Notification.CATEGORY_REMINDER)
                .setLocalOnly(true).setVisibility(Notification.VISIBILITY_PRIVATE)
                .setTimeoutAfter(24 * 60 * 60_000L).setAutoCancel(true);
        if (Build.VERSION.SDK_INT >= 29) builder.setAllowSystemGeneratedContextualActions(false);
        ctx.getSystemService(NotificationManager.class).notify(NOTICE, builder.build());
    }

    private RenewalAlerts() {}
}
