package ru.ukrytie.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import java.util.List;

/** Triggered only by the explicit, immutable action in a notification. */
public final class MailCopyReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        Uri uri = intent.getData();
        if (!"ru.ukrytie.mobile.COPY_MAIL_CODE".equals(intent.getAction()) || uri == null
                || !"ukrytie-mail".equals(uri.getScheme()) || !"copy".equals(uri.getAuthority())) return;
        List<String> ids = uri.getPathSegments();
        if (ids.size() != 2) return;
        Context app = context.getApplicationContext();
        PendingResult result = goAsync();
        new Thread(() -> {
            try { MailAlerts.copy(app, ids.get(0), ids.get(1)); }
            finally { result.finish(); }
        }, "ukrytie-copy-mail-code").start();
    }
}
