package ru.ukrytie.mobile;

/** Readiness, not proof of end-to-end delivery. */
enum ParkingCheck {
    OFF("Сигналы выключены. Включите их на экране парковки."),
    EXPIRED("Доступ к сигналам истёк. Выключите и снова включите сигналы."),
    OFFLINE("Сервер не ответил. Проверьте сеть и повторите проверку."),
    UNAVAILABLE("Сервер временно не может проверить сигналы. Повторите позже."),
    POLL("Сервер доступен. Для этого подключения работает периодическая проверка без push."),
    NO_GOOGLE("Сервер доступен. Сервисы Google недоступны на этом устройстве."),
    NO_WORKER("Сервер доступен. Служба отправки push пока не готова."),
    STARTING("Сервер доступен. Телефон ещё не подключился к push."),
    READY("Сервер и телефон готовы к приёму push.");

    final String text;
    ParkingCheck(String text) { this.text = text; }

    static ParkingCheck connection(boolean configured, boolean google, boolean worker,
                                   boolean bound, boolean local) {
        if (!configured) return POLL;
        if (!google) return NO_GOOGLE;
        if (!worker) return NO_WORKER;
        return bound && local ? READY : STARTING;
    }

    static ParkingCheck failed(int code) {
        if (code == 401 || code == 403) return EXPIRED;
        return code == 0 ? OFFLINE : UNAVAILABLE;
    }

    String explain(boolean enabled, boolean quiet, boolean live, boolean running) {
        String android = !enabled ? "Android блокирует уведомления. Проверьте разрешение и канал «Парковка»."
                : quiet ? "Уведомления разрешены. Канал работает без звука." : "Android разрешает уведомления.";
        String qr = live ? "QR-код активен." : "QR-код отключён. Включите его для приёма сигналов.";
        String extra = "";
        if (this == POLL || this == NO_GOOGLE || this == NO_WORKER || this == STARTING)
            extra = running ? " Идёт проверка в фоне." : " Сигналы могут приходить с задержкой.";
        String test = enabled ? "\n\nПроба проверяет показ на этом телефоне. Для проверки всей доставки откройте QR-код на другом устройстве." : "";
        return android + "\n\n" + qr + "\n" + text + extra + test;
    }
}
