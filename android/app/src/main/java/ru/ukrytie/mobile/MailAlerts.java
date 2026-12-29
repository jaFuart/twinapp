package ru.ukrytie.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.os.SystemClock;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Pattern;

final class MailAlerts {
    static final String MAIL_CHANNEL = "incoming_mail";
    private static final String SERVICE_CHANNEL = "mail_listener";
    static final int SERVICE_ID = 1;
    private static final int MESSAGE_ID = 2, JOB_ID = 0x554b01;
    private static final Pattern CURSOR = Pattern.compile("0|[1-9][0-9]{0,18}");
    private static final Pattern UUID = Pattern.compile("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}");
    private static final Pattern CODE = Pattern.compile("[0-9]{4,8}");
    private static final AtomicBoolean polling = new AtomicBoolean();
    private static final ExecutorService revocations = Executors.newSingleThreadExecutor();
    private static AlertSession active;
    private static String rotatingToken;
    private static long rotationUntil;

    static void channels(Context ctx) {
        NotificationManager manager = ctx.getSystemService(NotificationManager.class);
        NotificationChannel mail = new NotificationChannel(MAIL_CHANNEL, "Новые письма", NotificationManager.IMPORTANCE_DEFAULT);
        mail.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        NotificationChannel listener = new NotificationChannel(SERVICE_CHANNEL, "Проверка почты", NotificationManager.IMPORTANCE_LOW);
        listener.setShowBadge(false);
        manager.createNotificationChannel(mail);
        manager.createNotificationChannel(listener);
    }

    static boolean available(Context ctx) {
        NotificationManager manager = ctx.getSystemService(NotificationManager.class);
        NotificationChannel channel = manager.getNotificationChannel(MAIL_CHANNEL);
        return (Build.VERSION.SDK_INT < 33 || ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                == PackageManager.PERMISSION_GRANTED) && manager.areNotificationsEnabled()
                && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static synchronized boolean enabled(Context ctx) {
        return AlertSession.prefs(ctx).contains("subscription");
    }

    private static synchronized AlertSession session(Context ctx) {
        if (active == null) {
            try { active = AlertSession.load(ctx); }
            catch (Exception unreadable) { clear(ctx); }
        }
        return active;
    }

    static synchronized JSONObject continuation(Context ctx, ServerConnection server) {
        AlertSession previous = session(ctx);
        JSONObject data = new JSONObject();
        if (previous == null || !previous.server.savedValue().equals(server.savedValue())) return data;
        String cursor = AlertSession.prefs(ctx).getString("cursor", "");
        if (!CURSOR.matcher(cursor).matches()) return data;
        try {
            data.put("previous_token", previous.token).put("previous_cursor", cursor);
        } catch (JSONException invalid) { throw new IllegalStateException(invalid); }
        // The server can invalidate the old token before its replacement reaches the Activity.
        rotatingToken = previous.token;
        rotationUntil = SystemClock.elapsedRealtime() + 45000L;
        return data;
    }

    static synchronized void endContinuation(String previousToken) {
        if (previousToken != null && previousToken.equals(rotatingToken)) rotatingToken = null;
    }

    private static boolean rotating(AlertSession owner) {
        return owner.token.equals(rotatingToken) && SystemClock.elapsedRealtime() < rotationUntil;
    }

    static void enable(Activity activity, ServerConnection server, String token, String cursor) throws Exception {
        enable(activity, server, token, cursor, false, null);
    }

    static synchronized void enable(Activity activity, ServerConnection server, String token, String cursor,
                                   boolean resumed, String previousToken) throws Exception {
        Context ctx = activity.getApplicationContext();
        if (token == null || !token.matches("[A-Za-z0-9_-]{43}")) throw new IOException("Сервер не выдал разрешение.");
        try {
            if (!server.origin.startsWith("https://") || cursor == null || !CURSOR.matcher(cursor).matches()) {
                throw new IOException("Проверьте версию сервера и подключение к сети.");
            }
            channels(ctx);
            if (!available(ctx)) throw new IOException("Разрешите уведомления в настройках Android.");
            AlertSession previous = session(ctx);
            boolean transfer = resumed && previous != null && previous.token.equals(previousToken)
                    && previous.server.savedValue().equals(server.savedValue());
            AlertSession next;
            if (transfer) {
                // A poll might have posted another page while subscribe was in flight.
                String latest = AlertSession.prefs(ctx).getString("cursor", "");
                if (CURSOR.matcher(latest).matches() && (latest.length() > cursor.length()
                        || (latest.length() == cursor.length() && latest.compareTo(cursor) > 0))) cursor = latest;
                next = new AlertSession(server, token, previous.generation);
            } else {
                disable(ctx);
                next = new AlertSession(server, token);
            }
            next.save(ctx, cursor);
            active = next;
            JobInfo background = new JobInfo.Builder(JOB_ID, new ComponentName(ctx, MailCheckJob.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true)
                    .setPeriodic(15 * 60 * 1000L).build();
            if (ctx.getSystemService(JobScheduler.class).schedule(background) != JobScheduler.RESULT_SUCCESS) {
                throw new IOException("Android не запланировал фоновую проверку почты.");
            }
            ctx.startForegroundService(new Intent(ctx, MailListenerService.class));
        } catch (Exception failure) {
            if (active != null && active.token.equals(token)) clear(ctx);
            revoke(server, token);
            throw failure;
        } finally { endContinuation(previousToken); }
    }

    static void onVisible(Activity activity) {
        if (!enabled(activity)) return;
        if (!available(activity)) { disable(activity); return; }
        if (!MailListenerService.running) {
            try { activity.startForegroundService(new Intent(activity, MailListenerService.class)); }
            catch (IllegalStateException unavailable) { /* JobScheduler still checks when allowed. */ }
        }
    }

    static synchronized void disable(Context ctx) {
        AlertSession old = session(ctx);
        clear(ctx);
        if (old != null) revoke(old.server, old.token);
    }

    private static void clear(Context ctx) {
        active = null;
        rotatingToken = null;
        AlertSession.prefs(ctx).edit().clear().commit();
        ctx.getSystemService(JobScheduler.class).cancel(JOB_ID);
        ctx.stopService(new Intent(ctx, MailListenerService.class));
        NotificationManager manager = ctx.getSystemService(NotificationManager.class);
        for (android.service.notification.StatusBarNotification item : manager.getActiveNotifications()) {
            if (item.getId() == MESSAGE_ID && item.getTag() != null && item.getTag().startsWith("mail:"))
                manager.cancel(item.getTag(), MESSAGE_ID);
        }
    }

    static void revoke(ServerConnection server, String token) {
        revocations.execute(() -> {
            try { AlertTransport.request(server, token, "unsubscribe", true); }
            catch (Exception unavailable) { /* The phone discarded its grant; session revocation also invalidates it. */ }
        });
    }

    private static boolean wifi(Context ctx) {
        ConnectivityManager manager = ctx.getSystemService(ConnectivityManager.class);
        NetworkCapabilities caps = manager.getNetworkCapabilities(manager.getActiveNetwork());
        return caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
    }

    enum Result { STOPPED, READY, MORE, RETRY }

    static Result poll(Context ctx) {
        if (!polling.compareAndSet(false, true)) return Result.READY;
        AlertSession owner = null;
        try {
            if (!available(ctx)) { disable(ctx); return Result.STOPPED; }
            String cursor;
            synchronized (MailAlerts.class) {
                owner = session(ctx);
                if (owner == null) return Result.STOPPED;
                cursor = AlertSession.prefs(ctx).getString("cursor", "");
            }
            if (!CURSOR.matcher(cursor).matches()) throw new IOException("Повреждена позиция входящих");
            if (!wifi(ctx)) return Result.RETRY;
            JSONObject reply = AlertTransport.request(owner.server, owner.token, "events?cursor=" + cursor, false);
            String next = reply.getString("cursor");
            if (!CURSOR.matcher(next).matches()) throw new IOException("Недопустимая позиция входящих");
            JSONArray items = reply.getJSONArray("items");
            boolean more = reply.getBoolean("has_more");
            if (items.length() > 30 || (more && cursor.equals(next))) throw new IOException("Недопустимая страница входящих");
            synchronized (MailAlerts.class) {
                if (session(ctx) != owner) return enabled(ctx) ? Result.READY : Result.STOPPED;
                for (int i = 0; i < items.length(); i++) post(ctx, owner, items.getJSONObject(i));
                if (!cursor.equals(next) && !AlertSession.prefs(ctx).edit().putString("cursor", next).commit()) return Result.RETRY;
            }
            return more ? Result.MORE : Result.READY;
        } catch (AlertTransport.Status error) {
            if (error.value == 401 || error.value == 403) {
                synchronized (MailAlerts.class) {
                    if (owner == null || session(ctx) != owner) return enabled(ctx) ? Result.READY : Result.STOPPED;
                    if (rotating(owner)) return Result.READY;
                    clear(ctx);
                }
                return Result.STOPPED;
            }
            return Result.RETRY;
        } catch (Exception transientFailure) { return Result.RETRY; }
        finally { polling.set(false); }
    }

    private static PendingIntent openApp(Context ctx) {
        Intent open = new Intent(ctx, MainActivity.class).setAction(Intent.ACTION_MAIN);
        return PendingIntent.getActivity(ctx, 0, open, PendingIntent.FLAG_IMMUTABLE);
    }

    static Notification listener(Context ctx) {
        return new Notification.Builder(ctx, SERVICE_CHANNEL).setSmallIcon(R.drawable.ic_new_mail)
                .setContentTitle("Твин").setContentText("Ожидание новых писем")
                .setContentIntent(openApp(ctx)).setOngoing(true).setOnlyAlertOnce(true)
                .setShowWhen(false).setLocalOnly(true).build();
    }

    private static void post(Context ctx, AlertSession owner, JSONObject message) throws Exception {
        String id = message.getString("id");
        if (!UUID.matcher(id).matches()) throw new IOException("Недопустимый идентификатор письма");
        String label = message.getString("identity_label");
        String subject = message.getString("subject").trim();
        if (subject.isEmpty()) subject = "Без темы";
        String title = label.isEmpty() ? "Новое письмо" : "Новое письмо · " + label;
        Notification publicVersion = new Notification.Builder(ctx, MAIL_CHANNEL)
                .setSmallIcon(R.drawable.ic_new_mail).setContentTitle("Новое письмо").build();
        Notification.Builder n = new Notification.Builder(ctx, MAIL_CHANNEL).setSmallIcon(R.drawable.ic_new_mail)
                .setContentTitle(title).setContentText(subject).setPublicVersion(publicVersion)
                .setVisibility(Notification.VISIBILITY_PRIVATE).setLocalOnly(true).setOnlyAlertOnce(true)
                .setCategory(Notification.CATEGORY_EMAIL).setContentIntent(openApp(ctx)).setAutoCancel(true)
                .setWhen(message.getLong("received_at") * 1000L);
        String code = message.optString("verification_code", "");
        if (CODE.matcher(code).matches()) {
            Uri data = new Uri.Builder().scheme("ukrytie-mail").authority("copy")
                    .appendPath(owner.generation).appendPath(id).build();
            Intent copy = new Intent(ctx, MailCopyReceiver.class).setAction("ru.ukrytie.mobile.COPY_MAIL_CODE").setData(data);
            PendingIntent action = PendingIntent.getBroadcast(ctx, 0, copy, PendingIntent.FLAG_IMMUTABLE);
            Notification.Action.Builder button = new Notification.Action.Builder(null, "Скопировать код", action);
            if (Build.VERSION.SDK_INT >= 31) button.setAuthenticationRequired(true);
            n.addAction(button.build()).setStyle(new Notification.BigTextStyle().bigText(subject + "\nКод подтверждения: " + code));
        }
        ctx.getSystemService(NotificationManager.class).notify("mail:" + id, MESSAGE_ID, n.build());
    }

    private static boolean unlocked(Context ctx) { return !ctx.getSystemService(KeyguardManager.class).isKeyguardLocked(); }

    static void copy(Context ctx, String generation, String id) {
        if (!UUID.matcher(id).matches()) return;
        AlertSession owner = session(ctx);
        if (owner == null || !owner.generation.equals(generation)) return;
        if (!unlocked(ctx)) { feedback(ctx, "Разблокируйте телефон для копирования."); return; }
        try {
            if (!wifi(ctx)) throw new IOException("Сеть недоступна");
            JSONObject reply = AlertTransport.request(owner.server, owner.token, "code/" + id, false);
            String code = reply.getString("verification_code");
            if (!CODE.matcher(code).matches()) throw new IOException("Недопустимый код");
            synchronized (MailAlerts.class) {
                if (owner != session(ctx) || !unlocked(ctx) || !available(ctx)) return;
                ClipData clip = ClipData.newPlainText("Код подтверждения", code);
                PersistableBundle extras = new PersistableBundle();
                extras.putBoolean("android.content.extra.IS_SENSITIVE", true);
                clip.getDescription().setExtras(extras);
                ctx.getSystemService(ClipboardManager.class).setPrimaryClip(clip);
                ctx.getSystemService(NotificationManager.class).cancel("mail:" + id, MESSAGE_ID);
            }
            if (Build.VERSION.SDK_INT < 33) feedback(ctx, "Код скопирован");
        } catch (AlertTransport.Status error) {
            synchronized (MailAlerts.class) {
                if (session(ctx) != owner) return;
                if (error.value == 401 || error.value == 403) {
                    if (rotating(owner)) {
                        feedback(ctx, "Подключение обновляется. Повторите нажатие.");
                        return;
                    }
                    clear(ctx);
                    feedback(ctx, "Доступ к уведомлениям завершён.");
                } else if (error.value == 404 || error.value == 410) {
                    ctx.getSystemService(NotificationManager.class).cancel("mail:" + id, MESSAGE_ID);
                    feedback(ctx, "Код из этого письма больше недоступен.");
                } else feedback(ctx, "Не удалось получить код. Повторите нажатие.");
            }
        } catch (Exception unavailable) {
            feedback(ctx, "Проверьте сеть и нажмите «Скопировать код» ещё раз.");
        }
    }

    private static void feedback(Context ctx, String text) {
        new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(ctx, text, Toast.LENGTH_SHORT).show());
    }
}
