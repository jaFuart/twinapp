package ru.ukrytie.mobile;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

final class RenewalJson {
    private static ApiClient.ApiException invalid() {
        return new ApiClient.ApiException(0, "REMINDER_FORMAT",
                "Не удалось прочитать календарь. Обновите список подписок.");
    }

    static JSONObject body(Renewal row) throws ApiClient.ApiException {
        try {
            JSONObject result = new JSONObject().put("name", row.name).put("amount_minor", row.amount)
                    .put("first_date", row.first.toString()).put("interval", row.period.wire())
                    .put("notice_days", row.noticeDays).put("active", row.active)
                    .put("identity_id", row.identity.isEmpty() ? JSONObject.NULL : row.identity)
                    .put("card_name", row.cardName).put("last4", row.last4);
            if (!row.id.isEmpty()) result.put("version", row.version);
            return result;
        } catch (JSONException e) { throw invalid(); }
    }

    static Renewal row(JSONObject item) throws ApiClient.ApiException {
        try {
            if (!(item.opt("version") instanceof Integer) || !(item.opt("amount_minor") instanceof Integer)
                    || !(item.opt("notice_days") instanceof Integer) || !(item.opt("active") instanceof Boolean)
                    || !item.has("identity_id") || !Renewal.validId(item.getString("id"))) throw invalid();
            for (String field : new String[] {"name", "first_date", "interval", "card_name", "last4"})
                if (!(item.opt(field) instanceof String)) throw invalid();
            if (!item.isNull("identity_id") && !Renewal.validId(item.getString("identity_id"))) throw invalid();
            return new Renewal(item.getString("id"), item.getInt("version"), item.getString("name"),
                    item.getInt("amount_minor"), LocalDate.parse(item.getString("first_date")),
                    Renewal.Period.valueOf(item.getString("interval").toUpperCase(Locale.ROOT)),
                    item.getInt("notice_days"), item.isNull("identity_id") ? "" : item.getString("identity_id"),
                    item.getString("card_name"), item.getString("last4"), item.getBoolean("active"));
        } catch (JSONException | IllegalArgumentException | DateTimeParseException e) { throw invalid(); }
    }

    static List<Renewal> list(JSONObject data) throws ApiClient.ApiException {
        JSONArray array = data.optJSONArray("items");
        if (array == null || array.length() > 200) throw invalid();
        List<Renewal> rows = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (int i = 0; i < array.length(); i++) {
            JSONObject value = array.optJSONObject(i);
            if (value == null) throw invalid();
            Renewal row = row(value);
            if (!seen.add(row.id)) throw invalid();
            rows.add(row);
        }
        return rows;
    }

    private RenewalJson() {}
}
