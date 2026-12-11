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
        Status(int value) { super("HTTP " + value); this.value = value; }
    }

    static JSONObject request(ServerConnection server, String token, String path, boolean post) throws Exception {
        HttpURLConnection c = server.open("/mobile/notifications/" + path);
        try {
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setConnectTimeout(2500);
            c.setReadTimeout(3500);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("Authorization", "Bearer " + token);
            c.setRequestProperty("Cache-Control", "no-store");
            c.setRequestProperty("User-Agent", "Ukrytie-Android/1");
            if (post) {
                c.setRequestMethod("POST");
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("Origin", server.origin);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(2);
                try (OutputStream out = c.getOutputStream()) { out.write(new byte[]{'{', '}'}); }
            }
            int status = c.getResponseCode();
            if (status != 200) throw new Status(status);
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
}
