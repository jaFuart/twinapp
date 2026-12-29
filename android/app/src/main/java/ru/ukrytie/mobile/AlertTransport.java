package ru.ukrytie.mobile;

import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;

final class AlertTransport {
    static final class Status extends IOException {
        final int value;
        final boolean renewPush;
        Status(int value, boolean renewPush) {
            super("HTTP " + value);
            this.value = value;
            this.renewPush = renewPush;
        }
    }

    static JSONObject request(ServerConnection server, String token, String path, boolean post) throws Exception {
        return send(server, token, "/mobile/notifications/" + path, post ? new JSONObject() : null);
    }

    static JSONObject parking(AlertSession grant, String path, JSONObject body) throws Exception {
        return send(grant.server, grant.token, "/parking/notifications/" + path, body);
    }

    private static JSONObject send(ServerConnection server, String token, String path, JSONObject json) throws Exception {
        HttpURLConnection c = server.open(path);
        try {
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setConnectTimeout(2500);
            c.setReadTimeout(3500);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("Authorization", "Bearer " + token);
            c.setRequestProperty("Cache-Control", "no-store");
            c.setRequestProperty("User-Agent", "Twin-Android/1");
            if (json != null) {
                byte[] bytes = json.toString().getBytes(StandardCharsets.UTF_8);
                c.setRequestMethod("POST");
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("Origin", server.origin);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream out = c.getOutputStream()) { out.write(bytes); }
            }
            int status = c.getResponseCode();
            if (status != 200) throw new Status(status, status == 409 && path.equals("/parking/notifications/push")
                    && renewRequired(c));
            try (InputStream input = c.getInputStream(); ByteArrayOutputStream body = new ByteArrayOutputStream()) {
                byte[] block = new byte[4096];
                int n;
                while ((n = input.read(block)) != -1) {
                    if (body.size() + n > 1024 * 1024) throw new IOException("Ответ слишком велик");
                    body.write(block, 0, n);
                }
                return new JSONObject(body.toString("UTF-8"));
            }
        } finally { c.disconnect(); }
    }

    private static boolean renewRequired(HttpURLConnection c) {
        try (InputStream input = c.getErrorStream()) {
            byte[] data = new byte[4096];
            int n, count = 0;
            while (count < data.length && (n = input.read(data, count, data.length - count)) != -1) count += n;
            return count < data.length && "PARKING_PUSH_RENEW".equals(
                    new JSONObject(new String(data, 0, count, StandardCharsets.UTF_8)).getJSONObject("error").optString("code"));
        } catch (Exception unreadable) { return false; }
    }
}
