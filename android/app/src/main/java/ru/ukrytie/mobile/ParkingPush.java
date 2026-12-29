package ru.ukrytie.mobile;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.SystemClock;

import com.google.android.gms.common.ConnectionResult;
import com.google.android.gms.common.GoogleApiAvailabilityLight;
import com.google.android.gms.tasks.Tasks;
import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseOptions;
import com.google.firebase.messaging.FirebaseMessaging;

import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Only an opted-in parking grant may register this installation for wake-ups. */
final class ParkingPush {
    private static final ExecutorService worker = Executors.newSingleThreadExecutor();
    // Changes to the grant and to registration are serialized on ParkingAlerts.class.
    private static FirebaseApp firebase;
    private static ParkingPushConfig initialized;
    private static long revision, retryAt;
    private static boolean registering;

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("parking_push", Context.MODE_PRIVATE);
    }

    static ParkingPushConfig saved(Context context) {
        synchronized (ParkingAlerts.class) {
            AlertSession owner = ParkingAlerts.session(context);
            SharedPreferences p = prefs(context);
            if (owner == null || !owner.generation.equals(p.getString("owner", null))) return null;
            return ParkingPushConfig.parse(owner.server.origin, p.getString("project", null),
                    p.getString("app", null), p.getString("key", null));
        }
    }

    static boolean active(Context ctx) {
        synchronized (ParkingAlerts.class) {
            return initialized != null && initialized.matches(saved(ctx)) && prefs(ctx).getBoolean("active", false);
        }
    }

    static void restore(Context ctx) {
        synchronized (ParkingAlerts.class) {
            ParkingPushConfig config = saved(ctx);
            if (config != null && ParkingAlerts.available(ctx)) prepare(ctx, config);
        }
    }

    static boolean hasGoogle(Context ctx) {
        try {
            return GoogleApiAvailabilityLight.getInstance().isGooglePlayServicesAvailable(ctx) == ConnectionResult.SUCCESS;
        } catch (RuntimeException unavailable) { return false; }
    }

    private static boolean prepare(Context ctx, ParkingPushConfig config) {
        try {
            if (config.matches(initialized)) {
                if (!FirebaseMessaging.getInstance().isAutoInitEnabled())
                    FirebaseMessaging.getInstance().setAutoInitEnabled(true);
                return true;
            }
            if (!hasGoogle(ctx))
                return false;
            if (firebase != null) {
                FirebaseMessaging.getInstance().setAutoInitEnabled(false);
                firebase.delete();
                initialized = null;
                firebase = null;
            }
            firebase = FirebaseApp.initializeApp(ctx.getApplicationContext(), new FirebaseOptions.Builder()
                    .setApplicationId(config.app).setProjectId(config.project).setApiKey(config.key)
                    .setGcmSenderId(config.sender).build());
            FirebaseMessaging.getInstance().setAutoInitEnabled(true);
            initialized = config;
            return true;
        } catch (RuntimeException unavailable) {
            // Android without Play Services keeps using the local checker.
            return false;
        }
    }

    // Called with the grant lock held before the events request starts.
    static long revision() { return revision; }

    static void updated(Context context, AlertSession grant, JSONObject feed, long snapshot) {
        Context ctx = context.getApplicationContext();
        synchronized (ParkingAlerts.class) {
            // A feed read before onNewToken or a successful bind must not revoke the new token.
            if (grant != ParkingAlerts.session(ctx) || snapshot != revision) return;
            JSONObject spec = feed.optJSONObject("firebase");
            ParkingPushConfig config = spec == null ? null : ParkingPushConfig.parse(grant.server.origin,
                    spec.optString("project"), spec.optString("app_id"), spec.optString("api_key"));
            SharedPreferences p = prefs(ctx);
            if (config == null) {
                if (p.contains("owner")) disconnect(ctx);
                return;
            }
            boolean known = config.matches(saved(ctx));
            boolean ready = feed.optBoolean("ready");
            ParkingPushConfig.Binding binding = ParkingPushConfig.binding(known, p.getBoolean("bound", false),
                    feed.optBoolean("push"), p.getBoolean("renew", false));
            boolean bound = binding == ParkingPushConfig.Binding.BOUND;
            if (!known) {
                revision++;
                retryAt = 0;
                registering = false;
                p.edit().clear().putString("owner", grant.generation).putString("project", config.project)
                        .putString("app", config.app).putString("key", config.key).apply();
            }
            boolean supported = prepare(ctx, config);
            p.edit().putBoolean("ready", ready).putBoolean("bound", bound)
                    .putBoolean("renew", binding == ParkingPushConfig.Binding.REPLACE_TOKEN)
                    .putBoolean("active", bound && ready && supported).apply();
            if (supported && !bound && !registering && SystemClock.elapsedRealtime() >= retryAt)
                register(ctx, grant, config);
        }
    }

    static void rotated(Context context) {
        Context ctx = context.getApplicationContext();
        synchronized (ParkingAlerts.class) {
            ParkingPushConfig config = saved(ctx);
            if (config == null || !config.matches(initialized) || !ParkingAlerts.available(ctx)) return;
            prefs(ctx).edit().remove("renew").putBoolean("bound", false).putBoolean("active", false).apply();
            register(ctx, ParkingAlerts.session(ctx), config);
            ParkingJob.soon(ctx);
        }
    }

    private static void register(Context ctx, AlertSession grant, ParkingPushConfig config) {
        long turn = ++revision;
        registering = true;
        worker.execute(() -> {
            boolean ok = false;
            try {
                for (int attempt = 0; attempt < 2; attempt++) {
                    if (!current(ctx, grant, turn)) return;
                    FirebaseMessaging client = FirebaseMessaging.getInstance();
                    if (prefs(ctx).getBoolean("renew", false)) {
                        Tasks.await(client.deleteToken(), 9, TimeUnit.SECONDS);
                        synchronized (ParkingAlerts.class) {
                            if (!current(ctx, grant, turn)) return;
                            prefs(ctx).edit().remove("renew").apply();
                        }
                    }
                    String token = Tasks.await(client.getToken(), 9, TimeUnit.SECONDS);
                    if (!current(ctx, grant, turn)) return;
                    try {
                        JSONObject body = new JSONObject().put("project", config.project).put("token", token);
                        ok = AlertTransport.parking(grant, "push", body).getBoolean("ok");
                        break;
                    } catch (AlertTransport.Status error) {
                        if (attempt != 0 || !error.renewPush || !current(ctx, grant, turn)) break;
                        synchronized (ParkingAlerts.class) {
                            if (!current(ctx, grant, turn)) return;
                            prefs(ctx).edit().putBoolean("renew", true).apply();
                        }
                    }
                }
            } catch (Exception offline) {
                // A later poll will retry. Do not write Firebase or server errors to logs.
            } finally {
                synchronized (ParkingAlerts.class) {
                    if (revision == turn) {
                        registering = false;
                        retryAt = ok ? 0 : SystemClock.elapsedRealtime() + 60_000L;
                        if (ok && current(ctx, grant, turn)) {
                            revision++;
                            boolean active = prefs(ctx).getBoolean("ready", false);
                            prefs(ctx).edit().remove("renew").putBoolean("bound", true)
                                    .putBoolean("active", active).apply();
                            if (active) ctx.stopService(new Intent(ctx, ParkingService.class));
                            // Cover signals arriving between the first feed read and token binding.
                            ParkingJob.soon(ctx);
                        }
                    }
                }
            }
        });
    }

    private static boolean current(Context ctx, AlertSession grant, long turn) {
        synchronized (ParkingAlerts.class) {
            return revision == turn && grant == ParkingAlerts.session(ctx) && ParkingAlerts.available(ctx);
        }
    }

    static void changingGrant(Context ctx) {
        revision++;
        registering = false;
        retryAt = 0;
        prefs(ctx).edit().remove("bound").remove("active").remove("renew").apply();
    }

    static void disconnect(Context ctx) {
        changingGrant(ctx);
        prefs(ctx).edit().clear().apply();
        if (firebase == null) return;
        try {
            FirebaseMessaging client = FirebaseMessaging.getInstance();
            client.setAutoInitEnabled(false);
            worker.execute(() -> {
                try { Tasks.await(client.deleteToken(), 9, TimeUnit.SECONDS); }
                catch (Exception ignored) { /* The grant is separately revoked at Twin. */ }
            });
        } catch (RuntimeException unavailable) { /* Registration is already disabled locally. */ }
    }
}
