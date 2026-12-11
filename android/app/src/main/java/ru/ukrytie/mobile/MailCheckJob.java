package ru.ukrytie.mobile;

import android.app.job.JobParameters;
import android.app.job.JobService;
import android.os.Handler;
import android.os.Looper;

public final class MailCheckJob extends JobService {
    private volatile JobParameters current;

    @Override public boolean onStartJob(JobParameters params) {
        if (MailListenerService.running || !MailAlerts.enabled(this)) return false;
        current = params;
        new Thread(() -> {
            MailAlerts.Result result = MailAlerts.Result.MORE;
            while (current == params && result == MailAlerts.Result.MORE) result = MailAlerts.poll(this);
            boolean retry = result == MailAlerts.Result.RETRY;
            new Handler(Looper.getMainLooper()).post(() -> {
                if (current == params) {
                    current = null;
                    jobFinished(params, retry);
                }
            });
        }, "ukrytie-mail-job").start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        current = null;
        return MailAlerts.enabled(this);
    }
}
