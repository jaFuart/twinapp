package ru.ukrytie.mobile;

import java.util.regex.Pattern;

/** Only the listed messages can be rendered or sent, including notification actions. */
final class Parking {
    static final int TIMEOUT_SECONDS = 20 * 60;
    static final int MAX_SIGNALS = 12;
    private static final Pattern ID = Pattern.compile("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}");
    private static final Pattern ROW = Pattern.compile("[01]+");

    enum Reason {
        BLOCKED("blocked", "Вы перекрыли выезд", "Выйду через 3 минуты", "Уже иду"),
        LIGHTS("lights", "У вас горят фары", "Спасибо, сейчас выключу", "Они погаснут сами"),
        WINDOW("window", "Открыто окно", "Спасибо, проверю", "Я рядом, уже иду");

        final String key, title;
        private final String first, second;

        Reason(String key, String title, String first, String second) {
            this.key = key;
            this.title = title;
            this.first = first;
            this.second = second;
        }

        static Reason parse(String key) {
            for (Reason value : values()) if (value.key.equals(key)) return value;
            throw new IllegalArgumentException("Неизвестный сигнал");
        }

        String answer(int index) {
            if (index == 0) return first;
            if (index == 1) return second;
            throw new IllegalArgumentException("Недопустимый ответ");
        }

        String action(int index) {
            if (this == LIGHTS && index == 0) return "Сейчас выключу";
            if (this == LIGHTS && index == 1) return "Погаснут сами";
            if (this == WINDOW && index == 1) return "Уже иду";
            return answer(index);
        }
    }

    static boolean id(String value) { return value != null && ID.matcher(value).matches(); }

    static boolean validAction(String current, String generation, String id, String answer) {
        return id(current) && current.equals(generation) && id(id) && ("0".equals(answer) || "1".equals(answer));
    }

    static boolean validMatrix(String[] matrix) {
        if (matrix == null || matrix.length < 29 || matrix.length > 185 || matrix.length % 4 != 1) return false;
        int n = matrix.length;
        for (int i = 0; i < n; i++) {
            String row = matrix[i];
            if (row == null || row.length() != n || !ROW.matcher(row).matches()
                    || !row.startsWith("0000") || !row.endsWith("0000")
                    || ((i < 4 || i >= n-4) && row.indexOf('1') >= 0)) return false;
        }
        return matrix[4].startsWith("1111111", 4) && matrix[4].startsWith("1111111", n-11)
                && matrix[n-5].startsWith("1111111", 4);
    }

    static final class Signal {
        final String id;
        final Reason reason;
        final int answer;
        final long created;
        final int remaining;

        Signal(String id, String key, int answer, long created, int remaining) {
            if (!id(id) || answer < -1 || answer > 1 || created <= 0 || remaining < 1 || remaining > TIMEOUT_SECONDS)
                throw new IllegalArgumentException("Некорректный сигнал");
            this.id = id;
            this.reason = Reason.parse(key);
            this.answer = answer;
            this.created = created;
            this.remaining = remaining;
        }
    }

    private Parking() {}
}
