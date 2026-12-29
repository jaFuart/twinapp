package ru.ukrytie.mobile;

import android.app.job.JobParameters;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

/** Best-effort fallback after a reboot or Android's foreground sync time limit. */
public final class ParkingJob extends JobService {
    static final int WAKE = 0x554b03;
    private final java.util.Set<JobParameters> current = new java.util.HashSet<>();

    static void soon(Context ctx) {
        if (!ParkingAlerts.enabled(ctx)) return;
        JobScheduler scheduler = ctx.getSystemService(JobScheduler.class);
        JobInfo.Builder job = new JobInfo.Builder(WAKE, new ComponentName(ctx, ParkingJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
        try {
            if (Build.VERSION.SDK_INT >= 31) {
                if (scheduler.schedule(job.setExpedited(true).build()) == JobScheduler.RESULT_SUCCESS) return;
                job.setExpedited(false);
            }
            scheduler.schedule(job.setOverrideDeadline(5_000L).build());
        } catch (IllegalStateException | SecurityException quota) {
            // The persisted periodic job is independent of the expedited quota.
        }
    }

    @Override public boolean onStartJob(JobParameters params) {
        if ((ParkingService.running && params.getJobId() != WAKE) || !ParkingAlerts.enabled(this)) return false;
        current.add(params);
        new Thread(() -> {
            boolean retry = ParkingAlerts.poll(this) < 0;
            new Handler(Looper.getMainLooper()).post(() -> {
                if (current.remove(params)) jobFinished(params, retry && ParkingAlerts.enabled(this));
            });
        }, "twin-parking-job").start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        current.remove(params);
        return ParkingAlerts.enabled(this);
    }
}
