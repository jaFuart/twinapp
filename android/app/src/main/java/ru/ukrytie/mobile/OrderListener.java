package ru.ukrytie.mobile;

import android.app.Notification;
import android.app.NotificationManager;
import android.content.ComponentName;
import android.content.Context;
import android.os.Build;
import android.os.Bundle;
import android.os.Process;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

/** Receives only new postings. No history import, notification actions or network access. */
public final class OrderListener extends NotificationListenerService {
    private static volatile boolean live;

    static boolean connected() { return live; }

    static boolean granted(Context context) {
        if (Build.VERSION.SDK_INT < 27) return live;
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        try {
            return manager != null && manager.isNotificationListenerAccessGranted(
                    new ComponentName(context, OrderListener.class));
        } catch (SecurityException unavailable) { return false; }
    }

    @Override public void onListenerConnected() {
        live = true;
        OrderStore.changed();
    }

    @Override public void onListenerDisconnected() {
        live = false;
        OrderStore.changed();
    }

    @Override public void onDestroy() {
        live = false;
        OrderStore.changed();
        super.onDestroy();
    }

    @Override public void onNotificationPosted(StatusBarNotification posted) {
        if (!live || posted == null || !Process.myUserHandle().equals(posted.getUser())) return;
        String pkg = posted.getPackageName();
        if (pkg == null || pkg.equals(getPackageName())) return;
        Notification n = posted.getNotification();
        if (n == null || n.visibility == Notification.VISIBILITY_SECRET
                || (n.flags & (Notification.FLAG_GROUP_SUMMARY | Notification.FLAG_FOREGROUND_SERVICE
                | Notification.FLAG_ONGOING_EVENT)) != 0
                || Notification.CATEGORY_MESSAGE.equals(n.category) || Notification.CATEGORY_EMAIL.equals(n.category)
                || Notification.CATEGORY_CALL.equals(n.category) || Notification.CATEGORY_PROMO.equals(n.category)) return;
        // Notification tags can include private data. Only a local deduplication hint survives.
        int hint = 31 * posted.getId() + (posted.getTag() == null ? 0 : posted.getTag().hashCode());
        OrderStore.receive(getApplicationContext(), pkg, posted.getPostTime(), hint, () -> extract(n.extras));
    }

    private static OrderParser.Fact extract(Bundle extras) {
        if (extras == null || extras.containsKey(Notification.EXTRA_MESSAGES)
                || extras.containsKey(Notification.EXTRA_HISTORIC_MESSAGES)
                || extras.containsKey(Notification.EXTRA_TEXT_LINES)) return null;
        StringBuilder text = new StringBuilder();
        for (String field : new String[]{Notification.EXTRA_TITLE, Notification.EXTRA_TITLE_BIG,
                Notification.EXTRA_TEXT, Notification.EXTRA_BIG_TEXT, Notification.EXTRA_SUB_TEXT,
                Notification.EXTRA_SUMMARY_TEXT}) {
            CharSequence part = extras.getCharSequence(field);
            if (part == null || part.length() == 0) continue;
            if (text.length() + part.length() > 4096) return null;
            String value = part.toString();
            if (text.indexOf(value) < 0) text.append(value).append(' ');
        }
        return OrderParser.parse("", text.toString());
    }
}
