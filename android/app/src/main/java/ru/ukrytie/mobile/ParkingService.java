package ru.ukrytie.mobile;

import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public final class ParkingService extends Service {
    static volatile boolean running;
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private int retry = 4;

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        ParkingAlerts.channels(this);
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(ParkingAlerts.SERVICE_ID, ParkingAlerts.listener(this),
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
            } else startForeground(ParkingAlerts.SERVICE_ID, ParkingAlerts.listener(this));
        } catch (IllegalStateException | SecurityException quota) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!ParkingAlerts.enabled(this) || !ParkingAlerts.available(this)) {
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
        int delay = ParkingAlerts.poll(this);
        if (delay == 0 || ParkingPush.active(this)) { stopSelf(); return; }
        if (delay < 0) {
            retry = Math.min(60, retry * 2);
            delay = retry;
        } else retry = 4;
        synchronized (worker) {
            if (!worker.isShutdown()) worker.schedule(this::check, delay, TimeUnit.SECONDS);
        }
    }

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
