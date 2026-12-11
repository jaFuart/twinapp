import { useEffect, useState, type FormEvent } from "react";

import { api } from "./data";
import { Logo } from "./ui";

type Privileges = { roles: string[]; csrf_token: string };
type Entry = {
  id: string;
  user_id?: string;
  kind?: string;
  state?: string;
  status?: string;
  action?: string;
  reason?: string;
  invoice?: number;
  created_at: number;
  attempts?: number;
  amount_minor?: number;
};
const reasons = {
  spam_report: "Жалоба на спам",
  abnormal_volume: "Аномальный объём отправки",
  operator_review: "Проверка сотрудником",
  appeal_approved: "Обращение одобрено",
};
export function Admin() {
  const [session, setSession] = useState<Privileges | null>(null),
    [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [code, setCode] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [section, setSection] = useState(""),
    [items, setItems] = useState<Entry[]>([]),
    [owner, setOwner] = useState(""),
    [action, setAction] = useState("suspend_outbound"),
    [reason, setReason] = useState("operator_review"),
    [done, setDone] = useState("");
  function enter(s: Privileges) {
    setSession(s);
    setSection(
      s.roles.some((x) => x === "support" || x === "abuse")
        ? "deliveries"
        : "billing/orders",
    );
    setPassword("");
    setCode("");
  }
  useEffect(() => {
    api<Privileges>("/admin/me")
      .then(enter)
      .catch(() => {});
  }, []);
  const rights = session?.roles || [];
  async function load() {
    if (!session || !section) return;
    const r = await api<{ items: Entry[] }>("/admin/" + section);
    setItems(r.items);
  }
  useEffect(() => {
    setItems([]);
    load().catch((e) => setError(e.message));
  }, [section, session]);
  async function run(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    setDone("");
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () =>
      enter(
        await api<Privileges>("/admin/auth/login", "POST", {
          email,
          password,
          code,
        }),
      ),
    );
  };
  async function restrict(e: FormEvent) {
    e.preventDefault();
    run(async () => {
      const headers = { "X-CSRF-Token": session!.csrf_token };
      await api("/admin/auth/step-up", "POST", { password, code }, headers);
      await api(
        "/admin/abuse-actions",
        "POST",
        { user_id: owner, action, reason },
        headers,
      );
      setPassword("");
      setCode("");
      setDone("Действие записано в журнал.");
      await load();
    });
  }
  return (
    <div className="admin-wrap">
      <header>
        <Logo />
        <a href="/">В кабинет</a>
      </header>
      <main>
        <div className="page-heading">
          <div>
            <h1>Служебный кабинет</h1>
            <p>Доступ сотрудников по роли с двухфакторным подтверждением.</p>
          </div>
        </div>
        {!session ? (
          <form className="form panel admin-login" onSubmit={submit}>
            <label>
              Почта сотрудника
              <input
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label>
              Пароль
              <input
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <label>
              Код подтверждения
              <input
                autoComplete="one-time-code"
                required
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
            <button className="btn primary" disabled={busy}>
              Войти
            </button>
          </form>
        ) : (
          <div className="settings-stack">
            <div className="detail-actions">
              <b>Роли: {rights.join(", ")}</b>
              <button
                className="btn secondary"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await api("/admin/auth/logout", "POST", undefined, {
                      "X-CSRF-Token": session.csrf_token,
                    });
                    setSession(null);
                    setItems([]);
                  })
                }
              >
                Выйти
              </button>
            </div>
            <div className="tabs">
              {[
                [
                  "deliveries",
                  "Доставки",
                  rights.includes("support") || rights.includes("abuse"),
                ],
                ["billing/orders", "Платежи", rights.includes("billing")],
                ["audit", "Журнал действий", rights.includes("abuse")],
              ].map(
                ([key, title, allow]) =>
                  allow && (
                    <button
                      key={String(key)}
                      className={section === key ? "active" : ""}
                      onClick={() => setSection(String(key))}
                    >
                      {title}
                    </button>
                  ),
              )}
            </div>
            <section className="panel">
              <div className="section-title">
                <h2>Последние операции</h2>
                <button
                  className="subtle-link"
                  disabled={busy}
                  onClick={() => run(load)}
                >
                  Обновить
                </button>
              </div>
              {items.length ? (
                items.map((r) => (
                  <div className="admin-entry" key={r.id}>
                    <b>
                      {r.kind ||
                        r.action ||
                        (r.invoice ? "Заказ " + r.invoice : "Операция")}
                    </b>
                    <span>{r.state || r.status || r.reason}</span>
                    {r.amount_minor !== undefined && (
                      <span>{r.amount_minor / 100} ₽</span>
                    )}
                    <small>
                      {new Date(r.created_at * 1000).toLocaleString("ru-RU")}
                    </small>
                    {r.user_id && <code>{r.user_id}</code>}
                  </div>
                ))
              ) : (
                <p>Записей пока нет.</p>
              )}
            </section>
            {rights.includes("abuse") && (
              <form className="panel form" onSubmit={restrict}>
                <h2>Ограничения аккаунта</h2>
                <label>
                  ID аккаунта
                  <input
                    required
                    value={owner}
                    onChange={(e) => setOwner(e.target.value)}
                  />
                </label>
                <label>
                  Действие
                  <select
                    value={action}
                    onChange={(e) => setAction(e.target.value)}
                  >
                    <option value="suspend_outbound">
                      Приостановить отправку
                    </option>
                    <option value="suspend_all">Приостановить аккаунт</option>
                    <option value="restore">Восстановить доступ</option>
                  </select>
                </label>
                <label>
                  Причина
                  <select
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  >
                    {Object.entries(reasons).map(([v, t]) => (
                      <option key={v} value={v}>
                        {t}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Пароль сотрудника
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
                <label>
                  Код MFA
                  <input
                    autoComplete="one-time-code"
                    required
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                  />
                </label>
                <button className="btn primary" disabled={busy}>
                  Подтвердить действие
                </button>
              </form>
            )}
          </div>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        {done && (
          <p role="status" className="notice">
            {done}
          </p>
        )}
      </main>
    </div>
  );
}
