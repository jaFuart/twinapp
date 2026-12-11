import { useEffect, useRef, useState, type FormEvent } from "react";
import { Check, Copy, Link2, Unlink } from "lucide-react";
import { api, type Identity } from "./data";
import { Logo } from "./ui";
import "./sharing.css";

const names = { label: "Название", email: "Почтовый псевдоним", site: "Сайт" };
type ShareField = keyof typeof names;
const keys = Object.keys(names) as ShareField[];
type LinkInfo = {
  id: string;
  fields: ShareField[];
  created_at: number;
  expires_at: number;
};
type Issued = LinkInfo & { url: string };
type Snapshot = {
  fields: Partial<Record<ShareField, string>>;
  expires_at: number;
};
const formatDate = (time: number) =>
  new Date(time * 1000).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

export function ContactSharing({
  identity,
  demo,
}: {
  identity: Identity;
  demo: boolean;
}) {
  const values = {
    label: identity.label,
    email: identity.email_alias.address,
    site: identity.site_host,
  };
  const path = "/identities/" + identity.id + "/shares";
  const [selected, setSelected] = useState<ShareField[]>(["email"]);
  const [hours, setHours] = useState(24);
  const [links, setLinks] = useState<LinkInfo[]>([]);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadVersion, setLoadVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [feedback, setFeedback] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (demo) return;
    let active = true;
    setLoading(true);
    setErr("");
    api<{ items: LinkInfo[] }>(path)
      .then((result) => {
        if (active) setLinks(result.items);
      })
      .catch((error) => {
        if (active) setErr(error.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [path, demo, loadVersion]);

  useEffect(() => {
    if (!links.length) return;
    const next = Math.min(...links.map((item) => item.expires_at)) * 1000;
    const timer = window.setTimeout(
      () => {
        const current = Date.now() / 1000;
        setLinks((items) => items.filter((item) => item.expires_at > current));
        setIssued((item) => (item && item.expires_at > current ? item : null));
      },
      Math.max(0, next - Date.now() + 50),
    );
    return () => window.clearTimeout(timer);
  }, [links]);

  async function create(event: FormEvent) {
    event.preventDefault();
    if (busy || !selected.length) return;
    setBusy(true);
    setErr("");
    setFeedback("");
    try {
      const result = await api<Issued>(path, "POST", {
        fields: selected,
        hours,
      });
      setIssued(result);
      setLinks((items) => [result, ...items]);
    } catch (error) {
      setErr((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    if (busy) return;
    setBusy(true);
    setErr("");
    setFeedback("");
    try {
      await api(path + "/" + id, "DELETE");
      setLinks((items) => items.filter((item) => item.id !== id));
      setIssued((item) => (item?.id === id ? null : item));
      setFeedback("Ссылка отозвана.");
    } catch (error) {
      setErr((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    if (!issued) return;
    try {
      await navigator.clipboard.writeText(issued.url);
      setFeedback("Ссылка скопирована.");
    } catch {
      inputRef.current?.focus();
      inputRef.current?.select();
      setFeedback("Ссылка выделена. Скопируйте её вручную.");
    }
  }

  return (
    <section className="share-panel" aria-label="Обмен контактом">
      <h3>Поделиться контактом</h3>
      {demo ? (
        <p>
          Войдите в аккаунт и откройте свой контакт, чтобы создать временную
          ссылку.
        </p>
      ) : (
        <>
          <p>
            Выберите, что увидит любой человек со ссылкой. Ссылка сохранит
            значения полей на момент создания.
          </p>
          <form className="share-create" onSubmit={create}>
            <fieldset
              disabled={busy || identity.email_alias.state !== "active"}
            >
              <legend>Поля для передачи</legend>
              {keys.map((key) => (
                <label key={key} className="share-option">
                  <input
                    type="checkbox"
                    checked={selected.includes(key)}
                    disabled={!values[key]}
                    onChange={(event) =>
                      setSelected((items) =>
                        event.target.checked
                          ? [...items, key]
                          : items.filter((field) => field !== key),
                      )
                    }
                  />
                  <span>
                    <strong>{names[key]}</strong>
                    <small>{values[key] || "Поле не заполнено"}</small>
                  </span>
                </label>
              ))}
            </fieldset>
            <label className="share-period">
              Срок действия
              <select
                value={hours}
                onChange={(e) => setHours(Number(e.target.value))}
              >
                <option value={1}>1 час</option>
                <option value={24}>24 часа</option>
                <option value={168}>7 дней</option>
              </select>
            </label>
            <button
              className="btn primary"
              type="submit"
              disabled={
                loading ||
                busy ||
                selected.length === 0 ||
                links.length >= 5 ||
                identity.email_alias.state !== "active"
              }
            >
              <Link2 size={16} />
              Создать ссылку
            </button>
            {identity.email_alias.state !== "active" && (
              <small>Для создания и открытия ссылок включите контакт.</small>
            )}
            {links.length >= 5 && (
              <small>
                Использованы все пять ссылок. Отзовите одну, чтобы создать
                новую.
              </small>
            )}
          </form>
          {issued && (
            <div className="share-result">
              <label>
                Ссылка для получателя
                <input
                  ref={inputRef}
                  readOnly
                  value={issued.url}
                  onFocus={(e) => e.currentTarget.select()}
                />
              </label>
              <button type="button" className="btn secondary" onClick={copy}>
                <Copy size={15} />
                Скопировать ссылку
              </button>
              <small>
                Скопируйте её до закрытия карточки. Позже здесь можно будет
                отозвать доступ.
              </small>
            </div>
          )}
          <div className="share-links">
            <h4>Действующие ссылки</h4>
            {loading ? (
              <p role="status">Загрузка ссылок…</p>
            ) : links.length === 0 && !err ? (
              <p>Ссылок пока нет.</p>
            ) : null}
            {links.map((item) => (
              <div key={item.id} className="share-row">
                <span>
                  <strong>
                    {item.fields.map((key) => names[key]).join(" · ")}
                  </strong>
                  <small>До {formatDate(item.expires_at)}</small>
                </span>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy}
                  onClick={() => revoke(item.id)}
                >
                  <Unlink size={14} />
                  Отозвать
                </button>
              </div>
            ))}
          </div>
          {feedback && (
            <p className="share-feedback" role="status">
              <Check size={15} />
              {feedback}
            </p>
          )}
          {err && (
            <div>
              <p className="error" role="alert">
                {err}
              </p>
              <button
                className="btn secondary"
                type="button"
                disabled={busy}
                onClick={() => setLoadVersion((version) => version + 1)}
              >
                Обновить список
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function SharedContactPage() {
  const [card, setCard] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    let timeout: number;
    let request: AbortController | undefined;
    async function read() {
      request?.abort();
      window.clearTimeout(timeout);
      const controller = new AbortController();
      request = controller;
      const token =
        new URLSearchParams(location.hash.slice(1)).get("token") || "";
      setCard(null);
      setError("");
      if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
        setError("Ссылка недоступна. Попросите владельца прислать новую.");
        return;
      }
      try {
        const response = await fetch("/api/v1/shared/resolve", {
          method: "POST",
          credentials: "omit",
          cache: "no-store",
          referrerPolicy: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token }),
          signal: controller.signal,
        });
        if (!response.ok)
          throw Error(
            response.status === 404 || response.status === 422
              ? "Ссылка недоступна. Попросите владельца прислать новую."
              : "Не удалось открыть карточку. Повторите попытку.",
          );
        const snapshot: Snapshot = await response.json();
        if (!active || controller.signal.aborted) return;
        setCard(snapshot);
        timeout = window.setTimeout(
          () => {
            setCard(null);
            setError("Срок действия ссылки истёк.");
          },
          Math.max(0, snapshot.expires_at * 1000 - Date.now()),
        );
      } catch (e) {
        if (active && !controller.signal.aborted)
          setError(
            e instanceof TypeError
              ? "Не удалось связаться с сервером."
              : (e as Error).message,
          );
      }
    }
    const visible = () => {
      if (document.visibilityState === "visible") void read();
    };
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) void read();
    };
    void read();
    window.addEventListener("hashchange", read);
    window.addEventListener("pageshow", restored);
    document.addEventListener("visibilitychange", visible);
    return () => {
      active = false;
      request?.abort();
      window.clearTimeout(timeout);
      window.removeEventListener("hashchange", read);
      window.removeEventListener("pageshow", restored);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [retry]);

  return (
    <main className="shared-page">
      <header>
        <Logo />
      </header>
      <section className="panel shared-card">
        <span className="icon-tile">
          <Link2 aria-hidden="true" />
        </span>
        <h1>Контакт по ссылке</h1>
        {card ? (
          <>
            <dl>
              {keys
                .filter((key) => card.fields[key])
                .map((key) => (
                  <div key={key}>
                    <dt>{names[key]}</dt>
                    <dd>{card.fields[key]}</dd>
                  </div>
                ))}
            </dl>
            <p>Ссылка действует до {formatDate(card.expires_at)}.</p>
          </>
        ) : error ? (
          <>
            <p role="alert">{error}</p>
            <button
              type="button"
              className="btn secondary"
              onClick={() => setRetry((value) => value + 1)}
            >
              Проверить ещё раз
            </button>
          </>
        ) : (
          <p role="status">Открываем контакт…</p>
        )}
      </section>
    </main>
  );
}
