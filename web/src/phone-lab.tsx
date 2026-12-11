import { useCallback, useEffect, useRef, useState } from "react";
import { MessageSquare, Phone } from "lucide-react";
import { api, ApiError, dateLabel } from "./data";
import "./phone-lab.css";

type CallState =
  | "ringing"
  | "dialing"
  | "connected"
  | "completed"
  | "missed"
  | "unanswered"
  | "canceled";
type Event = {
  seq: number;
  kind: "sms" | "call";
  direction: "in" | "out";
  state: CallState | "sent" | "received";
  text: string | null;
  created_at: number;
  answered_at: number | null;
  ended_at: number | null;
};
type Line = {
  number: string | null;
  enabled: boolean;
  version: number;
  events: Event[];
};
type Action =
  | "disable"
  | "enable"
  | "receive_sms"
  | "send_sms"
  | "receive_code"
  | "receive_call"
  | "place_call"
  | "answer"
  | "miss"
  | "cancel"
  | "hang_up";

const descriptions: Record<Event["state"], string> = {
  ringing: "Входящий звонок",
  dialing: "Набор номера",
  connected: "Разговор",
  completed: "Звонок завершён",
  missed: "Пропущенный звонок",
  unanswered: "Без ответа",
  canceled: "Вызов отменён",
  sent: "Вы",
  received: "Учебный магазин",
};
const localHost = ["localhost", "127.0.0.1", "[::1]"].includes(
  location.hostname,
);

export function PhoneLab({
  identityId,
  demo,
}: {
  identityId: string;
  demo: boolean;
}) {
  if (!localHost && location.protocol !== "file:") return null;
  if (demo)
    return (
      <section className="phone-lab">
        <h3>Учебный телефон</h3>
        <p className="muted">
          Войдите в локальный аккаунт, чтобы получить учебный номер для этого
          контакта, попробовать SMS и звонки.
        </p>
      </section>
    );
  return <PhoneLine key={identityId} identityId={identityId} />;
}

function PhoneLine({ identityId }: { identityId: string }) {
  const endpoint =
    "/identities/" + encodeURIComponent(identityId) + "/phone-lab";
  const [line, setLine] = useState<Line>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [incoming, setIncoming] = useState(false);
  const writePending = useRef(false);
  const load = useCallback(async () => {
    const next = await api<Line>(endpoint);
    setLine((previous) =>
      previous && previous.version > next.version ? previous : next,
    );
  }, [endpoint]);
  useEffect(() => {
    load().catch((e: Error) => setError(e.message));
    const refresh = () => {
      if (!writePending.current)
        load().catch((e: Error) => setError(e.message));
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [load]);
  const active = line?.events.find((e) =>
    ["ringing", "dialing", "connected"].includes(e.state),
  );
  const ringing = active?.state === "ringing" || active?.state === "dialing";
  useEffect(() => {
    if (!ringing) return;
    const timer = window.setInterval(() => {
      if (!document.hidden && !writePending.current)
        load().catch((e: Error) => setError(e.message));
    }, 3500);
    return () => window.clearInterval(timer);
  }, [ringing, load]);

  async function change(action?: Action) {
    if (writePending.current || !line) return;
    writePending.current = true;
    setBusy(true);
    setError("");
    try {
      const isSms = action === "receive_sms" || action === "send_sms";
      const next = await api<Line>(
        action ? endpoint + "/actions" : endpoint,
        "POST",
        action
          ? { action, version: line.version, ...(isSms ? { text } : {}) }
          : undefined,
      );
      setLine(next);
      if (isSms) setText("");
    } catch (e) {
      setError((e as Error).message);
      if (e instanceof ApiError && e.status === 409) {
        try {
          await load();
        } catch (err) {
          setError((err as Error).message);
        }
      }
    } finally {
      writePending.current = false;
      setBusy(false);
    }
  }

  return (
    <section className="phone-lab" aria-label="Учебный телефон">
      <div className="lab-heading">
        <h3>Учебный телефон</h3>
        {line?.number && <code>{line.number}</code>}
      </div>
      <p className="muted">
        Связь с учебным магазином внутри стенда. SMS и вызовы остаются на этом
        компьютере.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!line &&
        (error ? (
          <button
            className="btn"
            type="button"
            onClick={() => {
              setError("");
              load().catch((e: Error) => setError(e.message));
            }}
          >
            Повторить загрузку
          </button>
        ) : (
          <p className="muted" role="status">
            Загружаем историю…
          </p>
        ))}
      {line && !line.number && (
        <button
          className="btn primary"
          type="button"
          disabled={busy}
          onClick={() => change()}
        >
          Получить учебный номер
        </button>
      )}
      {line?.number && (
        <>
          <div className="lab-actions">
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => change(line.enabled ? "disable" : "enable")}
            >
              {line.enabled ? "Отключить номер" : "Включить номер"}
            </button>
            {!line.enabled && <span className="muted">Номер отключён</span>}
          </div>
          {line.enabled && (
            <>
              <div className="lab-composer">
                <h4>SMS</h4>
                <label>
                  Отправитель SMS
                  <select
                    value={incoming ? "in" : "out"}
                    onChange={(e) => setIncoming(e.target.value === "in")}
                  >
                    <option value="out">Мой учебный номер</option>
                    <option value="in">Учебный магазин</option>
                  </select>
                </label>
                <label>
                  Текст SMS
                  <textarea
                    rows={2}
                    maxLength={500}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                  />
                </label>
                <div className="lab-actions">
                  <button
                    className="btn primary"
                    type="button"
                    disabled={busy || !text.trim()}
                    onClick={() =>
                      change(incoming ? "receive_sms" : "send_sms")
                    }
                  >
                    {incoming ? "Получить SMS" : "Отправить SMS"}
                  </button>
                  <button
                    className="btn"
                    type="button"
                    disabled={busy}
                    onClick={() => change("receive_code")}
                  >
                    Получить SMS с кодом
                  </button>
                </div>
              </div>
              <div className="lab-call">
                <h4>Звонки</h4>
                {active ? (
                  <>
                    <p role="status">
                      <strong>{descriptions[active.state]}</strong> · Учебный
                      магазин
                    </p>
                    <div className="lab-actions">
                      {ringing && (
                        <>
                          <button
                            className="btn primary"
                            type="button"
                            disabled={busy}
                            onClick={() => change("answer")}
                          >
                            {active.state === "ringing"
                              ? "Принять"
                              : "Ответить за магазин"}
                          </button>
                          <button
                            className="btn"
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              change(
                                active.state === "ringing" ? "miss" : "cancel",
                              )
                            }
                          >
                            {active.state === "ringing"
                              ? "Пропустить"
                              : "Отменить вызов"}
                          </button>
                        </>
                      )}
                      {active.state === "connected" && (
                        <button
                          className="btn"
                          type="button"
                          disabled={busy}
                          onClick={() => change("hang_up")}
                        >
                          Завершить звонок
                        </button>
                      )}
                    </div>
                  </>
                ) : (
                  <div className="lab-actions">
                    <button
                      className="btn"
                      type="button"
                      disabled={busy}
                      onClick={() => change("receive_call")}
                    >
                      Входящий звонок
                    </button>
                    <button
                      className="btn"
                      type="button"
                      disabled={busy}
                      onClick={() => change("place_call")}
                    >
                      Позвонить в магазин
                    </button>
                  </div>
                )}
              </div>
            </>
          )}
          <div className="lab-history">
            <h4>История связи</h4>
            {line.events.length === 0 ? (
              <p className="muted">
                Здесь появятся сообщения и звонки этого номера.
              </p>
            ) : (
              <ol>
                {line.events.map((event) => (
                  <li key={event.seq}>
                    {event.kind === "sms" ? (
                      <MessageSquare size={16} aria-label="SMS" />
                    ) : (
                      <Phone size={16} aria-label="Звонок" />
                    )}
                    <div>
                      <strong>{descriptions[event.state]}</strong>
                      {event.kind === "sms" ? (
                        <p>{event.text}</p>
                      ) : (
                        <p>
                          {event.direction === "in"
                            ? "Из магазина"
                            : "В магазин"}
                          {event.answered_at !== null &&
                            event.ended_at !== null &&
                            " · " +
                              Math.max(0, event.ended_at - event.answered_at) +
                              " с"}
                        </p>
                      )}
                    </div>
                    <time
                      dateTime={new Date(event.created_at * 1000).toISOString()}
                    >
                      {dateLabel(event.created_at)}
                    </time>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </>
      )}
    </section>
  );
}
