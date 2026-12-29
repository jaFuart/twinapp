package ru.ukrytie.mobile;

import android.app.Application;

public final class TwinApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        ParkingPush.restore(this);
    }
}
