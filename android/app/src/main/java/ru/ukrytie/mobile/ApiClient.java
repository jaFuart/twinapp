package ru.ukrytie.mobile;

import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.net.ssl.SSLException;

/** Credentials and transport belong to this particular server. */
final class ApiClient {
    final ServerConnection server;
    private static final String COOKIE = "ukrytie_session";
    private static final Pattern SESSION_COOKIE = Pattern.compile("^ukrytie_session=([A-Za-z0-9_-]{43})(?:;|$)");
    private static final Pattern UUID = Pattern.compile("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}");
    private static final Pattern CODE = Pattern.compile("[0-9]{4,8}");
    private static final int MAX_RESPONSE = 4 * 1024 * 1024;
    private volatile Session session;
    private final Handler timer = new Handler(Looper.getMainLooper());
    private final Runnable expireKey = this::lockVault;
    private VaultCipher vault;
    private long keyExpiresAt;
    private long vaultEpoch;
    private volatile Runnable onExpiry;

    ApiClient(ServerConnection server) {
        this.server = server;
    }

    JSONObject checkConnection() throws ApiException {
        JSONObject data = request("/health/ready", null, null, null).data;
        if (!Boolean.TRUE.equals(data.opt("ok"))) throw invalidReply();
        return data;
    }

    static final class ApiException extends IOException {
        public final int status;
        public final String code;

        ApiException(int status, String code, String message) {
            super(message);
            this.status = status;
            this.code = code;
        }
    }

    private static final class Session {
        final String cookie;
        final String csrf;
        final String ownerId;

        Session(String cookie, String csrf, String ownerId) {
            this.cookie = cookie;
            this.csrf = csrf;
            this.ownerId = ownerId;
        }
    }

    private static final class Reply {
        final JSONObject data;
        final String cookieHeader;

        Reply(JSONObject data, String cookieHeader) {
            this.data = data;
            this.cookieHeader = cookieHeader;
        }
    }

    boolean hasSession() {
        return session != null;
    }

    String ownerId() {
        Session current = session;
        return current == null ? "" : current.ownerId;
    }

    private Session requireSession() throws ApiException {
        Session current = session;
        if (current == null) throw new ApiException(401, "AUTH_REQUIRED", "Войдите в аккаунт.");
        return current;
    }

    JSONObject login(String email, String password) throws ApiException {
        return authenticate("/auth/login", object("email", email, "password", password));
    }

    JSONObject remember(String email, String password, String publicKey) throws ApiException {
        JSONObject body = object("email", email, "password", password);
        try { body.put("android_key", publicKey); }
        catch (JSONException error) { throw invalidReply(); }
        return authenticate("/auth/login", body);
    }

    JSONObject deviceChallenge(String credential) throws ApiException {
        JSONObject data = request("/auth/android/challenge", object("credential", credential), null, null).data;
        if (!data.optString("challenge").matches("[A-Za-z0-9_-]{43}")) throw invalidReply();
        return data;
    }

    JSONObject resumeDevice(String credential, String challenge, String signature) throws ApiException {
        JSONObject body = object("credential", credential, "challenge", challenge);
        try { body.put("signature", signature); }
        catch (JSONException error) { throw invalidReply(); }
        return authenticate("/auth/android/resume", body);
    }

    JSONObject mfa(String token, String code) throws ApiException {
        return authenticate("/auth/login/mfa", object("token", token, "code", code));
    }

    private synchronized JSONObject authenticate(String path, JSONObject body) throws ApiException {
        if (hasSession()) throw new ApiException(0, "ALREADY_SIGNED_IN", "Сначала выйдите из текущего аккаунта.");
        Reply reply = request(path, body, null, null);
        if (reply.data.optBoolean("mfa_required")) {
            String challenge = reply.data.optString("token", "");
            if (challenge.isEmpty() || challenge.length() > 256) throw invalidReply();
            return object("mfa_required", true, "token", challenge);
        }
        Matcher cookie = SESSION_COOKIE.matcher(reply.cookieHeader == null ? "" : reply.cookieHeader);
        String csrf = reply.data.optString("csrf_token", "");
        String owner = reply.data.optString("id", "");
        if (!cookie.find() || !csrf.matches("[0-9a-f]{64}") || !UUID.matcher(owner).matches()) throw invalidReply();
        String credential = reply.data.optString("android_credential", "");
        if (!credential.isEmpty() && !credential.matches("[A-Za-z0-9_-]{43}")) throw invalidReply();
        session = new Session(cookie.group(1), csrf, owner);
        return object("mfa_required", false, "android_credential", credential);
    }

    JSONObject cards(String cursor) throws ApiException {
        return request("/identities?limit=30" + cursorParam(cursor), null, requireSession(), null).data;
    }

    JSONObject organize(String id, int version, String field, Object value) throws ApiException {
        if (!("folder".equals(field) || "star".equals(field) || "category".equals(field))) throw invalidReply();
        JSONObject body = object("version", version, field, value);
        JSONObject card = request("/identities/" + checkedId(id) + "/organizer", body, requireSession(), null).data;
        if (!id.equals(card.optString("id")) || card.optJSONObject("organizer") == null) throw invalidReply();
        return card;
    }

    JSONObject stepUp(String password, String code) throws ApiException {
        JSONObject body = object("password", password, "code", code == null || code.isEmpty() ? JSONObject.NULL : code);
        return request("/auth/step-up", body, requireSession(), null).data;
    }

    synchronized void lockVault() {
        vaultEpoch++;
        timer.removeCallbacks(expireKey);
        if (vault != null) vault.lock();
        vault = null;
    }

    void onSessionExpiry(Runnable callback) { onExpiry = callback; }

    synchronized long vaultEpoch() { return vaultEpoch; }

    synchronized boolean vaultOpen() { return vault != null && vaultReady(vault.keyId); }

    synchronized boolean unlockVault(VaultCipher candidate, long epoch) {
        if (session == null || epoch != vaultEpoch) {
            candidate.lock();
            return false;
        }
        lockVault();
        vault = candidate;
        long lifetime = 10 * 60_000L;
        keyExpiresAt = SystemClock.elapsedRealtime() + lifetime;
        timer.postDelayed(expireKey, lifetime);
        return true;
    }

    synchronized boolean vaultReady(String keyId) {
        if (vault != null && (!vault.keyId.equals(keyId) || SystemClock.elapsedRealtime() >= keyExpiresAt)) lockVault();
        return vault != null;
    }

    private synchronized VaultCipher requireVault() throws ApiException {
        requireSession();
        if (vault == null || !vaultReady(vault.keyId)) {
            throw new ApiException(0, "VAULT_LOCKED", "Введите ключ хранилища ещё раз.");
        }
        return vault;
    }

    JSONObject autofillList(JSONObject target) throws ApiException {
        JSONObject page = autofillItems("list", target);
        if (!vaultReady(page.optString("key_id", ""))) return page;
        JSONArray items = page.optJSONArray("items");
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null) throw invalidReply();
            revealLogin(checkedId(item.optString("id")), item);
        }
        return page;
    }

    private String revealLogin(String id, JSONObject item) throws ApiException {
        try {
            if (item.has("login_box")) {
                JSONObject box = item.getJSONObject("login_box");
                VaultCipher key = requireVault();
                if (!id.equals(box.getString("id")) || !key.keyId.equals(box.getString("key_id"))) throw invalidReply();
                item.put("login", key.openField(id, box.getInt("version"), "login",
                        box.getString("nonce"), box.getString("ciphertext")));
            }
            String login = item.getString("login");
            if (!(item.opt("login") instanceof String) || login.isEmpty()
                    || login.codePointCount(0, login.length()) > 254 || login.indexOf(0) >= 0) throw invalidReply();
            return login;
        } catch (java.security.GeneralSecurityException | JSONException invalid) {
            throw invalidReply();
        }
    }

    JSONObject autofillFill(JSONObject target, String identityId) throws ApiException {
        JSONObject result = autofill("fill", withCard(target, identityId));
        if (result.has("password")) throw invalidReply();
        revealLogin(identityId, result);
        String password = PasswordHistory.current(requireVault(), identityId, result.optJSONObject("box"));
        try { result.put("password", password); }
        catch (JSONException invalid) { throw invalidReply(); }
        return result;
    }

    JSONObject autofillRegistrationStatus(JSONObject target) throws ApiException {
        JSONObject result = autofill("registration-status", target);
        switch (result.optString("state")) {
            case "new":
                break;
            case "empty":
            case "saved":
                checkRegistrationCard(result);
                if (!(result.opt("version") instanceof Integer) || result.optInt("version") < 0) throw invalidReply();
                break;
            case "unavailable":
                if (!(result.opt("reason") instanceof String)) throw invalidReply();
                break;
            default:
                throw invalidReply();
        }
        return result;
    }

    JSONObject autofillRegister(JSONObject target, String password, String expectedId, int version, String appLabel,
                                int minAddressLength, int maxAddressLength) throws ApiException {
        if (minAddressLength < 0 || minAddressLength > maxAddressLength || maxAddressLength > 254) throw invalidReply();
        String id = expectedId == null ? java.util.UUID.randomUUID().toString() : checkedId(expectedId);
        JSONObject box = PasswordHistory.updated(requireVault(), id, version, null, password);
        JSONObject body;
        try {
            body = new JSONObject(target.toString()).put("box", box);
            if (minAddressLength > 0) body.put("min_address_length", minAddressLength);
            if (maxAddressLength < 254) body.put("max_address_length", maxAddressLength);
            if (expectedId != null) body.put("expected_id", checkedId(expectedId));
            if (expectedId == null && target.has("package_name") && appLabel != null && !appLabel.isEmpty()) {
                body.put("app_label", appLabel);
            }
        } catch (JSONException invalid) { throw invalidReply(); }
        JSONObject result = autofill("registration", body);
        checkRegistrationCard(result);
        String status = result.optString("status");
        if (!id.equals(result.optString("id"))
                || !("unchanged".equals(status) || (expectedId == null ? "created" : "saved").equals(status))) {
            throw invalidReply();
        }
        return result;
    }

    private static void checkRegistrationCard(JSONObject card) throws ApiException {
        checkedId(card.optString("id"));
        String address = card.optString("address", "");
        if (!(card.opt("address") instanceof String) || address.length() > 254
                || !address.matches("[^\\s@\\p{Cntrl}]+@[^\\s@\\p{Cntrl}]+")) throw invalidReply();
    }

    JSONObject autofillSaveOptions(JSONObject target, String login) throws ApiException {
        JSONObject options = autofillItems("save-options", loginTarget(target));
        if (!vaultReady(options.optString("key_id", ""))) return options;
        if (!(options.opt("can_create") instanceof Boolean) || !(options.opt("snapshot") instanceof String))
            throw invalidReply();
        JSONArray matches = new JSONArray();
        JSONArray cards = options.optJSONArray("items");
        for (int i = 0; i < cards.length(); i++) {
            JSONObject card = cards.optJSONObject(i);
            if (card == null || !(card.opt("label") instanceof String)
                    || (card.has("address") && !(card.opt("address") instanceof String))
                    || !card.has("box") || (!card.isNull("box") && card.optJSONObject("box") == null)
                    || !(card.opt("version") instanceof Integer)
                    || card.optInt("version", -1) < 0) throw invalidReply();
            if (login.equals(revealLogin(checkedId(card.optString("id")), card))) matches.put(card);
        }
        try {
            options.put("items", matches);
            if (matches.length() > 0) options.put("can_create", false);
        } catch (JSONException invalid) { throw invalidReply(); }
        return options;
    }

    JSONObject autofillSave(JSONObject target, String login, String password, JSONObject card, String appLabel)
            throws ApiException {
        String id = card == null ? java.util.UUID.randomUUID().toString() : checkedId(card.optString("id"));
        int version = card == null ? 0 : card.optInt("version");
        JSONObject previous = card == null ? null : card.optJSONObject("box");
        JSONObject box = PasswordHistory.updated(requireVault(), id, version, previous, password);
        JSONObject body = loginTarget(target);
        try {
            body.put("box", box);
            if (card == null) {
                JSONObject refreshed = autofillSaveOptions(target, login);
                if (!vaultReady(refreshed.optString("key_id", "")) || !refreshed.optBoolean("can_create")) {
                    throw new ApiException(409, "VERSION_CONFLICT", "Список карточек изменился. Откройте форму ещё раз.");
                }
                VaultCipher key = requireVault();
                String nonce = VaultCipher.nonce();
                JSONObject loginBox = new JSONObject().put("id", id).put("key_id", key.keyId)
                        .put("version", 1).put("nonce", nonce).put("ciphertext", key.sealLogin(id, 1, nonce, login));
                body.put("action", "create").put("login_box", loginBox).put("snapshot", refreshed.getString("snapshot"));
                if (target.has("package_name") && appLabel != null && !appLabel.isEmpty()) body.put("app_label", appLabel);
            } else {
                body.put("action", "update").put("identity_id", id).put("version", version);
            }
        } catch (JSONException | java.security.GeneralSecurityException invalid) { throw invalidReply(); }
        JSONObject result = autofill("save", body);
        String status = result.optString("status");
        if (!id.equals(result.optString("id"))
                || !("unchanged".equals(status) || (card == null ? "created" : "updated").equals(status))) {
            throw invalidReply();
        }
        return result;
    }

    private JSONObject loginTarget(JSONObject target) throws ApiException {
        try { return new JSONObject(target.toString()).put("local_match", true); }
        catch (JSONException invalid) { throw invalidReply(); }
    }

    JSONObject autofillBindings(String identityId) throws ApiException {
        return autofillItems("bindings", object("identity_id", checkedId(identityId)));
    }

    JSONObject changeAppBinding(JSONObject target, String identityId, boolean bind) throws ApiException {
        return autofill(bind ? "bind" : "unbind", withCard(target, identityId));
    }

    private JSONObject withCard(JSONObject target, String identityId) throws ApiException {
        try { return new JSONObject(target.toString()).put("identity_id", checkedId(identityId)); }
        catch (JSONException invalid) { throw invalidReply(); }
    }

    private JSONObject autofillItems(String operation, JSONObject body) throws ApiException {
        JSONObject result = autofill(operation, body);
        if (result.optJSONArray("items") == null) throw invalidReply();
        return result;
    }

    private JSONObject autofill(String operation, JSONObject body) throws ApiException {
        if (ServerConnection.USB_ORIGIN.equals(server.origin)) {
            throw new ApiException(0, "WIFI_REQUIRED", "Подключите Твин к twinapp.ru или к серверу по Wi-Fi.");
        }
        return request("/mobile/autofill/" + operation, body, requireSession(), null).data;
    }

    java.util.List<Renewal> renewals() throws ApiException {
        return RenewalJson.list(request("/me/reminders", null, requireSession(), null).data);
    }

    Renewal saveRenewal(Renewal value, String key) throws ApiException {
        boolean create = value.id.isEmpty();
        if (create && (key == null || !UUID.matcher(key).matches())) throw invalidReply();
        String path = "/me/reminders" + (create ? "" : "/" + checkedId(value.id));
        JSONObject data = request(path, RenewalJson.body(value), requireSession(), create ? key : null,
                create ? "POST" : "PATCH").data;
        Renewal saved = RenewalJson.row(data);
        if ((!create && !value.id.equals(saved.id)) || saved.version != value.version + 1) throw invalidReply();
        return saved;
    }

    void removeRenewal(Renewal value) throws ApiException {
        JSONObject data = request("/me/reminders/" + checkedId(value.id), object("version", value.version),
                requireSession(), null, "DELETE").data;
        if (!Boolean.TRUE.equals(data.opt("removed"))) throw invalidReply();
    }

    JSONObject parkingCard(boolean create) throws ApiException {
        return request("/parking/card", create ? new JSONObject() : null, requireSession(), null).data;
    }

    JSONObject parkingSwitch(int version, boolean live) throws ApiException {
        return request("/parking/card/switch", object("version", version, "live", live), requireSession(), null).data;
    }

    JSONObject parkingRotate(int version) throws ApiException {
        return request("/parking/card/rotate", object("version", version), requireSession(), null).data;
    }

    JSONObject parkingSignals() throws ApiException {
        return request("/parking/signals", null, requireSession(), null).data;
    }

    JSONObject parkingReply(String id, int answer) throws ApiException {
        boolean close = answer == -1;
        if (!close && answer != 0 && answer != 1) throw invalidReply();
        return request("/parking/signals/" + checkedId(id) + (close ? "/close" : "/reply"),
                close ? new JSONObject() : object("answer", answer), requireSession(), null).data;
    }

    String parkingSubscribe(String previous) throws ApiException {
        JSONObject body = previous == null ? object("persistent", true)
                : object("previous_token", previous, "persistent", true);
        String token = request("/parking/notifications/subscribe", body, requireSession(), null).data.optString("token");
        if (!token.matches("[A-Za-z0-9_-]{43}")) throw invalidReply();
        return token;
    }

    JSONObject subscribeToMail(JSONObject continuation) throws ApiException {
        JSONObject subscription = request("/mobile/notifications/subscribe", continuation, requireSession(), null).data;
        if (!(subscription.opt("token") instanceof String) || subscription.optString("token").isEmpty()
                || !(subscription.opt("cursor") instanceof String) || !subscription.optString("cursor").matches("[0-9]{1,19}")) {
            throw invalidReply();
        }
        return subscription;
    }

    JSONObject createCard(String label, String site, String idempotencyKey) throws ApiException {
        if (idempotencyKey == null || !UUID.matcher(idempotencyKey).matches()) {
            throw new ApiException(0, "INVALID_KEY", "Откройте форму создания адреса ещё раз.");
        }
        JSONObject body = object("label", label, "site_host",
                site == null || site.trim().isEmpty() ? JSONObject.NULL : site.trim());
        return request("/identities", body, requireSession(), idempotencyKey).data;
    }

    JSONObject card(String id) throws ApiException {
        return request("/identities/" + checkedId(id), null, requireSession(), null).data;
    }

    JSONObject inbox(String cardId, String cursor) throws ApiException {
        String path = "/messages?inbox_summary=true&limit=" + (cardId == null ? "100" : "30&identity_id=" + checkedId(cardId))
                + cursorParam(cursor);
        JSONObject result = request(path, null, requireSession(), null).data;
        JSONArray items = result.optJSONArray("items");
        if (items == null) throw invalidReply();
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || !belongsToInbox(item, cardId == null ? checkedId(item.optString("identity_id")) : cardId))
                throw invalidReply();
        }
        return result;
    }

    JSONObject message(String cardId, String messageId) throws ApiException {
        Session current = requireSession();
        String path = "/messages/" + checkedId(messageId);
        JSONObject item = request(path, null, current, null).data;
        if (!messageId.equals(item.optString("id")) || !belongsToInbox(item, checkedId(cardId))) {
            throw new ApiException(404, "NOT_FOUND", "Письмо недоступно для этой карточки.");
        }
        if (!item.has("verification_code")) {
            throw new ApiException(0, "SERVER_VERSION", "Обновите локальный сервер Твина до версии с поддержкой Android.");
        }
        if (!item.isNull("verification_code") && (!(item.opt("verification_code") instanceof String)
                || !CODE.matcher(item.optString("verification_code")).matches())) throw invalidReply();
        if (!item.optBoolean("read")) {
            request(path + "/read", new JSONObject(), current, null);
            try {
                item.put("read", true);
            } catch (JSONException error) {
                throw invalidReply();
            }
        }
        return item;
    }

    private static boolean belongsToInbox(JSONObject item, String id) {
        return item != null && id.equals(item.optString("identity_id"))
                && "in".equals(item.optString("direction")) && "inbox".equals(item.optString("state"));
    }

    synchronized void logout() throws ApiException {
        lockVault();
        Session old = session;
        session = null;
        if (old == null) return;
        try {
            request("/auth/logout", new JSONObject(), old, null);
        } catch (ApiException error) {
            if (error.status != 401) {
                throw new ApiException(error.status, error.code,
                        "Вы вышли на телефоне. Сервер не подтвердил завершение сеанса. Его можно отозвать в кабинете.");
            }
        }
    }

    private static String checkedId(String id) throws ApiException {
        if (id == null || !UUID.matcher(id).matches()) throw invalidReply();
        return id;
    }

    private static String cursorParam(String cursor) throws ApiException {
        if (cursor == null || cursor.isEmpty()) return "";
        if (cursor.length() > 256) throw invalidReply();
        try {
            return "&cursor=" + URLEncoder.encode(cursor, "UTF-8");
        } catch (IOException error) {
            throw invalidReply();
        }
    }

    private static JSONObject object(String key1, Object value1, String key2, Object value2) throws ApiException {
        try {
            return new JSONObject().put(key1, value1).put(key2, value2);
        } catch (JSONException error) {
            throw invalidReply();
        }
    }

    private static JSONObject object(String key, Object value) throws ApiException {
        try {
            return new JSONObject().put(key, value);
        } catch (JSONException error) {
            throw invalidReply();
        }
    }

    private Reply request(String path, JSONObject body, Session credentials, String key) throws ApiException {
        return request(path, body, credentials, key, body == null ? "GET" : "POST");
    }

    private Reply request(String path, JSONObject body, Session credentials, String key, String method) throws ApiException {
        HttpURLConnection connection = null;
        try {
            connection = server.open(path);
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(6000);
            connection.setReadTimeout(12000);
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("Cache-Control", "no-store");
            connection.setRequestProperty("User-Agent", "Twin-Android/1");
            if (credentials != null) connection.setRequestProperty("Cookie", COOKIE + "=" + credentials.cookie);
            if (body != null) {
                connection.setRequestMethod(method);
                connection.setRequestProperty("Origin", server.origin);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                if (credentials != null) connection.setRequestProperty("X-CSRF-Token", credentials.csrf);
                if (key != null) connection.setRequestProperty("Idempotency-Key", key);
                byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
                connection.setDoOutput(true);
                connection.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream out = connection.getOutputStream()) {
                    out.write(bytes);
                }
            }
            int status = connection.getResponseCode();
            if (status == 401 && credentials != null) {
                synchronized (this) {
                    if (session == credentials) {
                        lockVault();
                        session = null;
                        if (onExpiry != null) timer.post(onExpiry);
                    }
                }
            }
            if (status < 200 || status >= 300) {
                throw serverError(status, read(connection.getErrorStream()));
            }
            return new Reply(new JSONObject(read(connection.getInputStream())), connection.getHeaderField("Set-Cookie"));
        } catch (ApiException error) {
            throw error;
        } catch (SSLException error) {
            throw new ApiException(0, "CERTIFICATE", ServerConnection.PUBLIC_ORIGIN.equals(server.origin)
                    ? "Не удалось подтвердить сертификат twinapp.ru. Проверьте дату на телефоне."
                    : "Не удалось подтвердить сертификат сервера. Сверьте строку подключения на компьютере и проверьте дату на телефоне.");
        } catch (IOException error) {
            String hint = ServerConnection.USB_ORIGIN.equals(server.origin)
                    ? "Проверьте кабель и команду adb reverse tcp:8080 tcp:8080."
                    : ServerConnection.PUBLIC_ORIGIN.equals(server.origin) ? "Проверьте доступ к интернету и попробуйте ещё раз."
                    : "Проверьте, что телефон и компьютер в одной сети, а сервер Wi-Fi на компьютере запущен.";
            throw new ApiException(0, "CONNECTION", "Нет связи с сервером " + server.origin + ". " + hint);
        } catch (JSONException error) {
            throw invalidReply();
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static ApiException invalidReply() {
        return new ApiException(0, "INVALID_RESPONSE", "Не удалось прочитать ответ локального сервера.");
    }

    private static ApiException serverError(int status, String text) {
        try {
            JSONObject detail = new JSONObject(text).getJSONObject("error");
            return new ApiException(status, detail.getString("code"), detail.getString("message"));
        } catch (JSONException ignored) {
            return new ApiException(status, "HTTP_ERROR", "Локальный сервер вернул ошибку HTTP " + status + ".");
        }
    }

    private static String read(InputStream stream) throws IOException {
        if (stream == null) return "";
        try (InputStream input = stream; ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
            byte[] chunk = new byte[8192];
            int count;
            while ((count = input.read(chunk)) != -1) {
                if (buffer.size() + count > MAX_RESPONSE) throw invalidReply();
                buffer.write(chunk, 0, count);
            }
            return buffer.toString("UTF-8");
        }
    }
}
