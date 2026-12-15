import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  Check,
  Mail,
  Monitor,
  KeyRound,
  LockKeyhole,
  Download,
  Trash2,
  Sparkles,
  PhoneOff,
  LogOut,
} from "lucide-react";
import { api, setCsrf } from "./data";
import type { Actions } from "./detail";
import { Toggle, Modal } from "./ui";
import { OrdersHistory } from "./orders";
import { ExtensionSettings } from "./extension";
import { lockVault, VaultAccess } from "./vault-access";

export function Plans(a: Actions & { login: () => void }) {
  const cat = a.space.catalog;
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [consent, agree] = useState(false);
  const key = useRef(crypto.randomUUID());
  async function checkout() {
    setBusy(true);
    try {
      const order = await api<{ id: string; checkout_url: string }>(
        "/checkout",
        "POST",
        {
          plan_version_id: "plus-v1",
          renewal_mode: "manual",
          consent_version: "manual-v1",
        },
        { "Idempotency-Key": key.current },
      );
      const url = new URL(order.checkout_url);
      if (url.protocol !== "https:" || url.hostname !== "auth.robokassa.ru")
        throw Error("Не удалось проверить адрес платёжной системы.");
      sessionStorage.setItem("ukrytie.order", order.id);
      location.assign(url.href);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  const [orderStatus, setOrderStatus] = useState("");
  async function checkOrder() {
    const id = sessionStorage.getItem("ukrytie.order");
    if (!a.demo && id)
      try {
        const r = await api<{ status: string }>(
          "/orders/" + encodeURIComponent(id),
        );
        setOrderStatus(r.status);
        if (r.status === "paid") await a.reload();
      } catch (e) {
        setError((e as Error).message);
      }
  }
  useEffect(() => {
    checkOrder();
  }, [a.demo]);
  return (
    <div className="settings-stack">
      <div className="plans">
        {cat.plans.map((p) => {
          const current = p.id === a.space.subscription.plan_id;
          return (
            <article
              key={p.id}
              className={"plan-box " + (p.id === "plus-v1" ? "plus" : "")}
            >
              <div className="section-title">
                <h2>
                  {p.id === "plus-v1" && <Sparkles size={22} />} {p.name}
                </h2>
                {current && (
                  <span className="tag">
                    {a.demo ? "В деморежиме" : "Ваш тариф"}
                  </span>
                )}
              </div>
              <div className="price">
                {p.price_minor / 100} ₽{" "}
                <small>{p.price_minor ? "за 30 дней" : "бесплатно"}</small>
              </div>
              <ul>
                {[
                  p.aliases === 3
                    ? "3 почтовых адреса за всё время"
                    : "До " + p.aliases + " действующих адресов",
                  p.incoming.toLocaleString("ru-RU") + " входящих за 30 дней",
                  p.replies + " ответов за 30 дней",
                  "Хранение писем — " + p.retention_days + " суток",
                  "Пересылка и блокировка отправителей",
                ].map((t) => (
                  <li key={t}>
                    <Check size={16} />
                    {t}
                  </li>
                ))}
              </ul>
              {p.id === "plus-v1" && (
                <>
                  {cat.checkout_available && !a.demo ? (
                    <>
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={consent}
                          onChange={(e) => agree(e.target.checked)}
                        />
                        Согласен на тестовую оплату на 30 дней без
                        автопродления.
                      </label>
                      <button
                        className="btn primary"
                        disabled={!consent || busy}
                        onClick={checkout}
                      >
                        Перейти к тестовой оплате
                      </button>
                    </>
                  ) : (
                    <small className="notice">
                      Оплата пока недоступна. Цена предложена для пилота.
                    </small>
                  )}
                </>
              )}
            </article>
          );
        })}
      </div>
      {error && <p className="error">{error}</p>}
      {orderStatus && (
        <div className="panel">
          <h3>
            {orderStatus === "paid"
              ? "Оплата подтверждена"
              : "Проверяем оплату"}
          </h3>
          <button className="subtle-link" onClick={checkOrder}>
            Обновить статус
          </button>
        </div>
      )}
      {!a.demo && (
        <OrdersHistory
          periodEnd={
            a.space.subscription.plan_id === "plus-v1"
              ? a.space.subscription.period_end
              : null
          }
        />
      )}
      <div className="panel inline-panel">
        <PhoneOff size={23} />
        <div>
          <h3>Телефония</h3>
          <p>
            Оператор для пилота ещё не подключён. Цена тарифов относится к
            почтовым функциям.
          </p>
        </div>
      </div>
    </div>
  );
}
type Device = {
  id: string;
  name: string;
  current: boolean;
  last_seen_at: number;
};
export function Settings(
  a: Actions & { login: () => void; logout: () => Promise<void> },
) {
  const [showVault, setShowVault] = useState(false);
  const [email, setEmail] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [devices, setDevices] = useState<Device[]>([]),
    [mfa, setMfa] = useState(false),
    [status, setStatus] = useState("active");
  const [action, setAction] = useState(""),
    [password, setPassword] = useState(""),
    [nextPassword, setNextPassword] = useState(""),
    [repeatPassword, setRepeatPassword] = useState(""),
    [extensionRevision, setExtensionRevision] = useState(0),
    [code, setCode] = useState(""),
    [confirmed, confirm] = useState(false),
    [result, setResult] = useState(""),
    [mfaToken, setMfaToken] = useState(""),
    [secret, setSecret] = useState(""),
    [codes, setCodes] = useState<string[]>([]);
  function refresh() {
    if (a.demo) return;
    return Promise.all([
      api<{ items: Device[] }>("/me/sessions"),
      api<{ mfa_enabled: boolean; status: string }>("/me"),
    ]).then(([d, m]) => {
      setDevices(d.items);
      setMfa(m.mfa_enabled);
      setStatus(m.status);
    });
  }
  useEffect(() => {
    refresh()?.catch((e) => setError(e.message));
  }, [a.demo]);
  function start(value: string) {
    if (a.demo) {
      a.login();
      return;
    }
    setAction(value);
    setPassword("");
    setNextPassword("");
    setRepeatPassword("");
    setCode("");
    setResult("");
    setError("");
    confirm(false);
    setMfaToken("");
    setSecret("");
    setCodes([]);
  }
  async function run(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function forward(e: FormEvent) {
    e.preventDefault();
    if (a.demo) {
      a.login();
      return;
    }
    run(async () => {
      await api("/me/forwarding", "POST", { email });
      await a.reload();
      setEmail("");
      a.notify("Письмо для подтверждения поставлено в очередь");
    });
  }
  async function secure(e: FormEvent) {
    e.preventDefault();
    run(async () => {
      if (action === "password") {
        if (nextPassword !== repeatPassword) throw Error("Новые пароли не совпадают.");
        if (nextPassword === password) throw Error("Новый пароль должен отличаться от текущего.");
        const session = await api<{ csrf_token: string }>("/me/password", "POST", {
          password, new_password: nextPassword, code: code || null,
        });
        setCsrf(session.csrf_token);
        lockVault();
        setPassword("");
        setNextPassword("");
        setRepeatPassword("");
        setCode("");
        setExtensionRevision((value) => value + 1);
        setResult("Пароль изменён. Остальные сеансы завершены. Если вы пользуетесь расширением, подключите его заново.");
        await refresh();
        return;
      }
      if (mfaToken) {
        const r = await api<{ recovery_codes: string[] }>(
          "/me/mfa/confirm",
          "POST",
          { token: mfaToken, code },
        );
        setMfaToken("");
        setSecret("");
        setCodes(r.recovery_codes);
        setResult("Сохраните одноразовые резервные коды в надёжном месте.");
        await refresh();
        return;
      }
      await api("/auth/step-up", "POST", { password, code: code || null });
      setPassword("");
      setCode("");
      if (action === "mfa") {
        if (mfa) {
          await api("/me/mfa", "DELETE");
          setResult("Двухфакторная защита отключена.");
        } else {
          const r = await api<{ secret: string; token: string }>(
            "/me/mfa/setup",
            "POST",
          );
          setSecret(r.secret);
          setMfaToken(r.token);
        }
      }
      if (action === "export") {
        const r = await api<{ id: string; download_token: string }>(
          "/me/exports",
          "POST",
        );
        const response = await fetch(
          "/api/v1/me/exports/" + r.id + "/download",
          {
            credentials: "same-origin",
            cache: "no-store",
            headers: { "X-Download-Token": r.download_token },
          },
        );
        if (!response.ok) throw Error("Не удалось скачать архив.");
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = "twin-export.zip";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
        setResult("Архив аккаунта подготовлен для скачивания.");
      }
      if (action === "delete") {
        const r = await api<{ purge_after: number }>("/me/deletion", "POST", {
          confirmed: true,
        });
        setResult(
          "Удаление запланировано на " +
            new Date(r.purge_after * 1000).toLocaleDateString("ru-RU") +
            ".",
        );
      }
      if (action === "cancel-delete") {
        await api("/me/deletion", "DELETE");
        setResult("Запрос на удаление отменён.");
      }
      await refresh();
    });
  }
  return (
    <div className="settings-stack">
      <ExtensionSettings key={extensionRevision} demo={a.demo} notify={a.notify} />
      {!a.demo && (
        <section className="panel">
          <div className="panel-heading">
            <span className="icon-tile">
              <KeyRound />
            </span>
            <div>
              <h2>Пароли сайтов</h2>
              <p>Один ключ для кабинета, расширения и Android.</p>
            </div>
          </div>
          <button
            className="btn secondary"
            aria-haspopup="dialog"
            onClick={() => setShowVault(true)}
          >
            Ключ хранилища
          </button>
          {showVault && (
            <Modal title="Ключ хранилища" onClose={() => setShowVault(false)}>
              <VaultAccess settings>
                {() => (
                  <p className="muted">
                    Хранилище открыто в этой вкладке на срок до 10 минут.
                    В расширении и на Android настройте разблокировку отдельно.
                  </p>
                )}
              </VaultAccess>
            </Modal>
          )}
        </section>
      )}
      <section className="panel">
        <div className="panel-heading">
          <span className="icon-tile">
            <Mail />
          </span>
          <div>
            <h2>Пересылка писем</h2>
            <p>{a.space.forwarding.outbound_paused
              ? "Пересылка и ответы временно отключены."
              : "Письма будут приходить в ваш подтверждённый ящик."}</p>
          </div>
        </div>
        {a.space.forwarding.address && (
          <div className="list-line">
            <span>{a.space.forwarding.address}</span>
            <button
              className="subtle-link"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await api("/me/forwarding", "DELETE");
                  await a.reload();
                })
              }
            >
              Отключить
            </button>
          </div>
        )}
        {a.space.forwarding.pending_address && (
          <p className="notice">
            Ожидает подтверждения: {a.space.forwarding.pending_address}
          </p>
        )}
        {a.space.forwarding.outbound_paused ? null : a.demo ? (
          <button className="btn secondary" onClick={a.login}>
            Войти и настроить
          </button>
        ) : (
          <form className="form inline-form" onSubmit={forward}>
            <label>
              Адрес для пересылки
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@example.ru"
              />
            </label>
            <button className="btn secondary" disabled={busy}>
              Подтвердить адрес
            </button>
          </form>
        )}
      </section>
      <section className="panel">
        <div className="panel-heading">
          <span className="icon-tile">
            <LockKeyhole />
          </span>
          <div>
            <h2>Безопасность</h2>
            <p>{a.demo ? "Доступна после входа в аккаунт." : a.space.email}</p>
          </div>
        </div>
        <Toggle
          label="Двухфакторная защита"
          description="Код из приложения-аутентификатора при входе."
          on={mfa}
          onChange={() => start("mfa")}
        />
        {devices.map((d) => (
          <div key={d.id} className="list-line">
            <Monitor size={18} />
            <span>
              {d.name} {d.current ? "· Это устройство" : ""}
            </span>
            {!d.current && (
              <button
                className="subtle-link"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await api("/me/sessions/" + d.id, "DELETE");
                    await refresh();
                  })
                }
              >
                Завершить
              </button>
            )}
          </div>
        ))}
        {!a.demo && (
          <div className="detail-actions">
            {status === "active" && (
              <button className="btn secondary" onClick={() => start("password")} disabled={busy}>
                <KeyRound size={15} />
                Сменить пароль
              </button>
            )}
            <button className="btn secondary" onClick={() => run(a.logout)} disabled={busy}>
              <LogOut size={15} />
              Выйти из аккаунта
            </button>
          </div>
        )}
      </section>
      <section className="panel">
        <h2>Управление данными</h2>
        <div className="detail-actions">
          <button className="btn secondary" onClick={() => start("export")}>
            <Download size={16} />
            Экспортировать
          </button>
          <button
            className="btn secondary danger-text"
            onClick={() =>
              start(status === "deletion_pending" ? "cancel-delete" : "delete")
            }
          >
            <Trash2 size={16} />
            {status === "deletion_pending"
              ? "Отменить удаление"
              : "Удалить аккаунт"}
          </button>
        </div>
      </section>
      {error && !action && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {action && (
        <Modal
          title={
            action === "password"
              ? "Сменить пароль аккаунта"
              : action === "mfa"
                ? "Двухфакторная защита"
                : action === "export"
                  ? "Экспорт данных"
                  : action === "delete"
                    ? "Удаление аккаунта"
                    : "Отмена удаления"
          }
          onClose={() => {
            if (!busy) start("");
          }}
        >
          {result ? (
            <div className="form">
              <p>{result}</p>
              {codes.length > 0 && <pre>{codes.join("\n")}</pre>}
              <button className="btn primary" onClick={() => start("")}>
                Готово
              </button>
            </div>
          ) : (
            <form className="form" onSubmit={secure}>
              {action === "password" && (
                <>
                  <input type="hidden" autoComplete="username" value={a.space.email} />
                  <p className="notice">
                    Вы останетесь в этом браузере. Твин завершит остальные сеансы и отключит
                    расширения. Ключ хранилища и пароли сайтов сохранятся.
                  </p>
                </>
              )}
              {secret ? (
                <>
                  <p>Добавьте этот ключ в приложение-аутентификатор.</p>
                  <code className="notice">{secret}</code>
                </>
              ) : (
                <label>
                  {action === "password" ? "Текущий пароль" : "Подтвердите пароль"}
                  <input
                    type="password"
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
              )}
              {action === "password" && (
                <>
                  <label>
                    Новый пароль
                    <input type="password" autoComplete="new-password" required
                      minLength={12} maxLength={1024} placeholder="Не менее 12 символов"
                      value={nextPassword} onChange={(e) => setNextPassword(e.target.value)} />
                  </label>
                  <label>
                    Повторите новый пароль
                    <input type="password" autoComplete="new-password" required
                      minLength={12} maxLength={1024}
                      value={repeatPassword} onChange={(e) => setRepeatPassword(e.target.value)} />
                  </label>
                </>
              )}
              {(mfa || secret) && (
                <label>
                  {action === "password" ? "Код из приложения или резервный код" : "Одноразовый код"}
                  <input
                    autoComplete="one-time-code"
                    required
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                  />
                </label>
              )}
              {action === "delete" && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    required
                    onChange={(e) => confirm(e.target.checked)}
                  />
                  Я понимаю, что доступ к адресам и письмам будет закрыт.
                </label>
              )}
              {error && <p className="error" role="alert">{error}</p>}
              <button className="btn primary" disabled={busy}>
                {busy ? "Подождите…" : action === "password" ? "Сохранить пароль" : "Подтвердить"}
              </button>
            </form>
          )}
        </Modal>
      )}
    </div>
  );
}
