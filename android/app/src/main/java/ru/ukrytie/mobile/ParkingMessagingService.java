package ru.ukrytie.mobile;

import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

public final class ParkingMessagingService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message) {
        ParkingPushConfig config = ParkingPush.saved(this);
        if (config != null && config.accepts(message.getFrom(), message.getData())) sync();
    }

    @Override public void onDeletedMessages() {
        if (ParkingPush.saved(this) != null) sync();
    }

    @Override public void onNewToken(String token) {
        // Re-read the current token on a worker so stale callbacks cannot bind a previous token.
        ParkingPush.rotated(this);
    }

    private void sync() {
        // The FCM payload is never displayed. Fetch pending items from the authenticated feed.
        if (ParkingAlerts.poll(this) < 0) ParkingJob.soon(this);
    }
}
