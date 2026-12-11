package ru.ukrytie.mobile;

import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public final class MailListenerService extends Service {
    static volatile boolean running;
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private int retrySeconds = 4;

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        MailAlerts.channels(this);
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(MailAlerts.SERVICE_ID, MailAlerts.listener(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
            } else {
                startForeground(MailAlerts.SERVICE_ID, MailAlerts.listener(this));
            }
        } catch (IllegalStateException | SecurityException quotaOrPermission) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!MailAlerts.enabled(this) || !MailAlerts.available(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            worker.execute(this::check);
        }
        return START_STICKY;
    }

    private void check() {
        MailAlerts.Result result = MailAlerts.poll(this);
        if (result == MailAlerts.Result.STOPPED) {
            stopSelf();
            return;
        }
        long delay = result == MailAlerts.Result.MORE ? 1 : 8;
        if (result == MailAlerts.Result.RETRY) {
            retrySeconds = Math.min(60, retrySeconds * 2);
            delay = retrySeconds;
        } else retrySeconds = 4;
        synchronized (worker) {
            if (!worker.isShutdown()) worker.schedule(this::check, delay, TimeUnit.SECONDS);
        }
    }

    // Android 15 limits dataSync foreground work. The periodic system job remains registered.
    @Override public void onTimeout(int startId, int fgsType) {
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override public void onDestroy() {
        running = false;
        synchronized (worker) { worker.shutdownNow(); }
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
