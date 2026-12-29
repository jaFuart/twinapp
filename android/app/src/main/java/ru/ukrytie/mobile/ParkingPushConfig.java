package ru.ukrytie.mobile;

import java.util.Map;

/** Public Firebase identifiers are accepted only from the fixed HTTPS origin. */
final class ParkingPushConfig {
    final String project, app, key, sender;

    private ParkingPushConfig(String project, String app, String key) {
        this.project = project;
        this.app = app;
        this.key = key;
        sender = app.split(":")[1];
    }

    static ParkingPushConfig parse(String origin, String project, String app, String key) {
        if (!ServerConnection.PUBLIC_ORIGIN.equals(origin) || project == null || app == null || key == null
                || !project.matches("[a-z][a-z0-9-]{4,28}[a-z0-9]")
                || !app.matches("1:[0-9]{5,20}:android:[a-f0-9]{8,64}")
                || !key.matches("AIza[A-Za-z0-9_-]{35}")) return null;
        return new ParkingPushConfig(project, app, key);
    }

    boolean matches(ParkingPushConfig other) {
        return other != null && project.equals(other.project) && app.equals(other.app) && key.equals(other.key);
    }

    enum Binding { REGISTER, REPLACE_TOKEN, BOUND }

    static Binding binding(boolean sameGrant, boolean local, boolean remote, boolean renewalPending) {
        if (!sameGrant) return Binding.REGISTER;
        // A missing binding after a confirmed registration means FCM retired that token.
        if (renewalPending || (local && !remote)) return Binding.REPLACE_TOKEN;
        return local && remote ? Binding.BOUND : Binding.REGISTER;
    }

    boolean accepts(String from, Map<String, String> data) {
        return sender.equals(from) && data != null && "parking.sync.v1".equals(data.get("kind"));
    }
}
