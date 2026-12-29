package ru.ukrytie.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import java.util.List;

public final class ParkingReplyReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        Uri data = intent.getData();
        if (!ParkingAlerts.REPLY.equals(intent.getAction()) || data == null
                || !"twin-parking".equals(data.getScheme()) || !"reply".equals(data.getAuthority())) return;
        List<String> parts = data.getPathSegments();
        if (parts.size() != 3) return;
        Context app = context.getApplicationContext();
        PendingResult result = goAsync();
        new Thread(() -> {
            try { ParkingAlerts.reply(app, parts.get(0), parts.get(1), parts.get(2)); }
            finally { result.finish(); }
        }, "twin-parking-reply").start();
    }
}
