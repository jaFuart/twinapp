package ru.ukrytie.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class RenewalReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        if (!RenewalAlerts.TRIGGER.equals(action) && !Intent.ACTION_BOOT_COMPLETED.equals(action)
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action) && !Intent.ACTION_TIME_CHANGED.equals(action)
                && !Intent.ACTION_TIMEZONE_CHANGED.equals(action)) return;
        if (!RenewalAlerts.enabled(context)) return;
        PendingResult result = goAsync();
        RenewalAlerts.wake(context, result::finish);
    }
}
