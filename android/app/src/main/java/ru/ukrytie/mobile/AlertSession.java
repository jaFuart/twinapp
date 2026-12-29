package ru.ukrytie.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import android.util.Base64;

import org.json.JSONObject;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;

/** The background reader has its own revocable credential; it never receives a login cookie. */
final class AlertSession {
    private static final String KEY = "ukrytie-mail-alerts-v1";
    final ServerConnection server;
    final String token;
    final String generation;

    AlertSession(ServerConnection server, String token) {
        this(server, token, UUID.randomUUID().toString());
    }

    AlertSession(ServerConnection server, String token, String generation) {
        this.server = server;
        this.token = token;
        this.generation = generation;
    }

    static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("mail_alerts", Context.MODE_PRIVATE);
    }

    String encrypted(String alias) throws Exception {
        byte[] clear = new JSONObject().put("server", server.savedValue()).put("token", token)
                .put("generation", generation).toString().getBytes(StandardCharsets.UTF_8);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, DeviceKeys.get(alias, true));
        return Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + "."
                + Base64.encodeToString(cipher.doFinal(clear), Base64.NO_WRAP);
    }

    void save(Context context, String cursor) throws Exception {
        String blob = encrypted(KEY);
        if (!prefs(context).edit().clear().putString("subscription", blob).putString("cursor", cursor).commit()) {
            throw new IOException("Не удалось сохранить разрешение уведомлений");
        }
    }

    static AlertSession load(Context context) throws Exception {
        String blob = prefs(context).getString("subscription", null);
        return decrypt(KEY, blob);
    }

    static AlertSession decrypt(String alias, String blob) throws Exception {
        if (blob == null) return null;
        String[] parts = blob.split("\\.", 2);
        if (parts.length != 2) throw new IOException("Повреждено разрешение уведомлений");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, DeviceKeys.get(alias, false), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
        JSONObject obj = new JSONObject(new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8));
        return new AlertSession(ServerConnection.savedHttps(obj.getString("server")), obj.getString("token"), obj.getString("generation"));
    }
}
