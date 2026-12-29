package ru.ukrytie.mobile;

import android.content.Context;

/** Shares only the foreground account in this process. */
final class FillAccount {
    private static volatile ApiClient active;
    private static String ownerKey;
    private static volatile long epoch;

    static long epoch() { return epoch; }

    static ApiClient paired(Context context) {
        String saved = context.getSharedPreferences("server", Context.MODE_PRIVATE).getString("connection", "");
        try { return new ApiClient(ServerConnection.savedHttps(saved)); }
        catch (IllegalArgumentException notPaired) { return null; }
    }

    static ApiClient current(Context context) {
        ApiClient client = active;
        if (client == null || !client.hasSession()) return null;
        String saved = context.getSharedPreferences("server", Context.MODE_PRIVATE).getString("connection", "");
        return client.server.savedValue().equals(saved) ? client : null;
    }

    static synchronized void signedIn(Context context, ApiClient api) {
        if (!api.hasSession() || ServerConnection.USB_ORIGIN.equals(api.server.origin)) return;
        android.content.SharedPreferences prefs = context.getSharedPreferences("server", Context.MODE_PRIVATE);
        if (!api.server.savedValue().equals(prefs.getString("connection", ""))) return;
        String identity = api.server.savedValue() + "\n" + api.ownerId();
        if (ownerKey != null && !ownerKey.equals(identity)) {
            epoch++;
            SaveDraft.invalidateAll();
        }
        String mailOwner = prefs.getString("mailOwner", "");
        if (MailAlerts.enabled(context) && !mailOwner.equals(identity)) {
            MailAlerts.disable(context);
            prefs.edit().remove("mailOwner").apply();
        }
        if (active != null && active != api) active.lockVault();
        Context app = context.getApplicationContext();
        OrderStore.bind(app, api);
        RenewalAlerts.bind(app, api);
        String accountId = api.ownerId();
        BiometricVault.bind(app, api);
        QuickLogin.bind(app, api);
        api.onSessionExpiry(() -> {
            if (active == api && !api.hasSession()) {
                OrderStore.signedOut(app);
                RenewalAlerts.expired(app, api, accountId);
                BiometricVault.clear(app);
                // Parking has its own revocable capability and survives normal login expiry.
            }
        });
        ownerKey = identity;
        active = api;
        ParkingAlerts.signedIn(app, api);
    }

    static synchronized void clear() {
        epoch++;
        SaveDraft.invalidateAll();
        if (active != null) active.lockVault();
        active = null;
        ownerKey = null;
    }
}
