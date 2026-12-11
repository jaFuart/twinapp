package ru.ukrytie.mobile;

import android.app.KeyguardManager;
import android.app.assist.AssistStructure;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.autofill.AutofillManager;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.LinkedHashMap;

/** Short-lived handoff between the system save request and the private review screen. */
final class SaveDraft {
    private static final long FORM_MS = 15 * 60_000L, REVIEW_MS = 5 * 60_000L;
    private static final LinkedHashMap<String, SaveDraft> entries = new LinkedHashMap<>();
    private static final Handler main = new Handler(Looper.getMainLooper());
    private final String key, pairing;
    private String ownerId;
    final FillForm form;
    private long expires;
    private byte[] filledDigest;
    private String login;
    private char[] password;
    private boolean opened;
    private final Runnable expiry;

    private SaveDraft(Context context, String key, FillForm form, ServerConnection server) {
        this.key = key;
        this.form = form;
        pairing = server.savedValue();
        ApiClient account = FillAccount.current(context);
        ownerId = account == null ? null : account.ownerId();
        expires = SystemClock.elapsedRealtime() + FORM_MS;
        expiry = () -> expire(key);
    }

    static synchronized boolean register(Context context, String key, FillForm form) {
        ApiClient paired = FillAccount.paired(context);
        if (paired == null || !enabled(context)) return false;
        while (entries.size() >= 32) discard(entries.keySet().iterator().next());
        SaveDraft entry = new SaveDraft(context, key, form, paired.server);
        entries.put(key, entry);
        main.postDelayed(entry.expiry, FORM_MS);
        return true;
    }

    static boolean enabled(Context context) {
        AutofillManager manager = context.getSystemService(AutofillManager.class);
        return manager != null && manager.hasEnabledAutofillServices()
                && !context.getSystemService(KeyguardManager.class).isKeyguardLocked();
    }

    boolean valid(Context context) {
        synchronized (SaveDraft.class) {
            ApiClient paired = FillAccount.paired(context);
            ApiClient active = FillAccount.current(context);
            return entries.get(key) == this && SystemClock.elapsedRealtime() < expires && enabled(context)
                    && paired != null && pairing.equals(paired.server.savedValue())
                    && (active == null || acceptsOwner(active))
                    && form.target.fingerprint.equals(FillTarget.signer(context, form.target.packageName));
        }
    }

    boolean attach(Context context, ApiClient account) {
        synchronized (SaveDraft.class) {
            if (!valid(context) || account == null || account != FillAccount.current(context) || !acceptsOwner(account)) return false;
            ownerId = account.ownerId();
            return true;
        }
    }

    boolean acceptsOwner(ApiClient account) {
        synchronized (SaveDraft.class) { return ownerId == null || ownerId.equals(account.ownerId()); }
    }

    private byte[] digest(String user, String secret) {
        try {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            hash.update(key.getBytes(StandardCharsets.US_ASCII));
            hash.update((byte) (user.length() >> 8));
            hash.update((byte) user.length());
            hash.update(user.getBytes(StandardCharsets.UTF_8));
            return hash.digest(secret.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException unavailable) { throw new IllegalStateException(unavailable); }
    }

    static synchronized void rememberFilled(String key, String login, String password) {
        SaveDraft entry = entries.get(key);
        if (entry != null && entry.password == null) entry.filledDigest = entry.digest(login, password);
    }

    static boolean accept(Context context, String key, AssistStructure structure) {
        SaveDraft entry;
        synchronized (SaveDraft.class) { entry = entries.get(key); }
        if (entry == null || !entry.valid(context)) return false;
        String[] submitted = entry.form.savedValues(context, structure);
        synchronized (SaveDraft.class) {
            if (submitted == null || !entry.valid(context) || entry.password != null) return false;
            if (entry.filledDigest != null && MessageDigest.isEqual(entry.filledDigest, entry.digest(submitted[0], submitted[1]))) {
                discard(key);
                return false;
            }
            ApiClient active = FillAccount.current(context);
            if (entry.ownerId == null && active != null) entry.ownerId = active.ownerId();
            entry.login = submitted[0];
            entry.password = submitted[1].toCharArray();
            entry.expires = SystemClock.elapsedRealtime() + REVIEW_MS;
            main.removeCallbacks(entry.expiry);
            main.postDelayed(entry.expiry, REVIEW_MS);
            return true;
        }
    }

    static synchronized SaveDraft open(Context ctx, String key) {
        SaveDraft entry = entries.get(key);
        if (entry == null || entry.password == null || entry.opened || !entry.valid(ctx)) return null;
        entry.opened = true;
        return entry;
    }

    String login() {
        synchronized (SaveDraft.class) { return login; }
    }

    String confirmedPassword(Context context, ApiClient account) {
        synchronized (SaveDraft.class) {
            return valid(context) && FillAccount.current(context) == account && ownerId != null
                    && acceptsOwner(account) && password != null ? new String(password) : null;
        }
    }

    long remaining() { return Math.max(0, expires - SystemClock.elapsedRealtime()); }

    void close() {
        synchronized (SaveDraft.class) { if (entries.get(key) == this) discard(key); }
    }

    private static synchronized void expire(String key) {
        SaveDraft entry = entries.get(key);
        if (entry != null && entry.remaining() == 0) discard(key);
    }

    static synchronized void discard(String key) {
        SaveDraft entry = entries.remove(key);
        if (entry == null) return;
        main.removeCallbacks(entry.expiry);
        if (entry.password != null) Arrays.fill(entry.password, '\0');
        entry.password = null;
        entry.filledDigest = null;
        entry.login = null;
    }

    static synchronized void invalidateAll() {
        for (String key : entries.keySet().toArray(new String[0])) discard(key);
    }
}
