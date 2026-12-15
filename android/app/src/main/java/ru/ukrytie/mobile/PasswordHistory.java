package ru.ukrytie.mobile;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;

/** Password history is opened and replaced on this device. Only the box goes on the wire. */
final class PasswordHistory {
    private static ApiClient.ApiException damaged() {
        return new ApiClient.ApiException(0, "INVALID_VAULT_BOX",
                "Не удалось проверить зашифрованные данные этой карточки. Обновите список и попробуйте снова.");
    }

    private static boolean valid(String password) {
        return !password.isEmpty() && password.codePointCount(0, password.length()) <= 1024
                && StandardCharsets.UTF_8.newEncoder().canEncode(password);
    }

    private static JSONArray read(VaultCipher key, String id, int version, JSONObject box)
            throws GeneralSecurityException, JSONException, ApiClient.ApiException {
        if (box == null || !id.equals(box.opt("id")) || !key.keyId.equals(box.opt("key_id"))
                || !Integer.valueOf(version).equals(box.opt("version")) || !(box.opt("count") instanceof Integer)) {
            throw damaged();
        }
        int count = box.getInt("count");
        String json = key.open(id, version, count, box.getString("nonce"), box.getString("ciphertext"));
        JSONArray entries = new JSONArray(json);
        if (entries.length() != count) throw damaged();
        for (int i = 0; i < count; i++) {
            JSONObject entry = entries.getJSONObject(i);
            if (!(entry.opt("value") instanceof String) || !valid(entry.getString("value"))
                    || !(entry.opt("set_at") instanceof Number) || entry.getLong("set_at") < 0) throw damaged();
        }
        return entries;
    }

    static String current(VaultCipher key, String id, JSONObject box) throws ApiClient.ApiException {
        if (box == null) throw damaged();
        try {
            return read(key, id, box.getInt("version"), box).getJSONObject(0).getString("value");
        } catch (GeneralSecurityException | JSONException invalid) {
            throw damaged();
        }
    }

    static JSONObject updated(VaultCipher key, String id, int version, JSONObject previous, String password)
            throws ApiClient.ApiException {
        if (!valid(password) || password.indexOf(0) >= 0) {
            throw new ApiClient.ApiException(0, "INVALID_PASSWORD", "Проверьте длину и символы пароля.");
        }
        try {
            JSONArray history = previous == null ? new JSONArray() : read(key, id, version, previous);
            if (history.length() > 0 && password.equals(history.getJSONObject(0).getString("value"))) return previous;
            JSONArray next = new JSONArray();
            next.put(new JSONObject().put("value", password).put("set_at", System.currentTimeMillis() / 1000));
            for (int i = 0; i < Math.min(history.length(), 4); i++) next.put(history.getJSONObject(i));
            String nonce = VaultCipher.nonce();
            String ciphertext = key.seal(id, version + 1, next.length(), nonce, next.toString());
            return new JSONObject().put("id", id).put("key_id", key.keyId).put("version", version + 1)
                    .put("count", next.length()).put("nonce", nonce).put("ciphertext", ciphertext);
        } catch (JSONException | GeneralSecurityException invalid) {
            throw damaged();
        }
    }
}
