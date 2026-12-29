package ru.ukrytie.mobile;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.LinkedHashMap;
import java.util.Map;

final class ParkingData {
    static final class Card {
        final String[] qr;
        final boolean live;
        final int version;
        final String domain;

        Card(JSONObject value, ServerConnection server) throws JSONException {
            version = value.getInt("version");
            live = value.getBoolean("live");
            boolean production = ServerConnection.PUBLIC_ORIGIN.equals(server.origin);
            String base = production ? ServerConnection.PUBLIC_ORIGIN : ServerConnection.USB_ORIGIN;
            String url = value.getString("url");
            if (version <= 0 || !url.startsWith(base + "/park#")
                    || !url.substring(base.length() + 6).matches("[a-zA-Z0-9_-]{32}"))
                throw new JSONException("Неверная ссылка для печати");
            domain = production ? "twinapp.ru" : "localhost:8080";
            JSONArray matrix = value.getJSONArray("qr");
            if (matrix.length() > 185) throw new JSONException("Слишком большой QR-код");
            qr = new String[matrix.length()];
            for (int i = 0; i < qr.length; i++) qr[i] = matrix.getString(i);
            if (!Parking.validMatrix(qr)) throw new JSONException("Повреждён QR-код");
        }
    }

    static Map<String, Parking.Signal> signals(JSONObject data, boolean pendingOnly) throws JSONException {
        JSONArray values = data.getJSONArray("signals");
        if (values.length() > Parking.MAX_SIGNALS) throw new JSONException("Слишком много сигналов");
        Map<String, Parking.Signal> output = new LinkedHashMap<>();
        for (int i = 0; i < values.length(); i++) {
            JSONObject item = values.getJSONObject(i);
            Parking.Signal signal = new Parking.Signal(item.getString("id"), item.getString("reason"),
                    item.isNull("answer") ? -1 : item.getInt("answer"), item.getLong("created_at"), item.getInt("remaining"));
            if ((pendingOnly && signal.answer != -1) || output.put(signal.id, signal) != null)
                throw new JSONException("Неожиданный сигнал");
        }
        return output;
    }

    private ParkingData() {}
}
