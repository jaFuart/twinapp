import { offline } from "./iris/navigation";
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
import { Brand, Icon, Switch } from "./iris/parts";
import type { Design } from "./iris/appearance";
import type { Page } from "./iris/navigation";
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
        const r = await api<{ status: string }>("/orders/" + encodeURIComponent(id));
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
            <article key={p.id} className={"plan-box " + (p.id === "plus-v1" ? "plus" : "")}>
              <div className="section-title">
                <h2>
                  {p.id === "plus-v1" && <Sparkles size={22} />} {p.name}
                </h2>
                {current && (
                  <span className="tag">{a.demo ? "В деморежиме" : "Ваш тариф"}</span>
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
                        Согласен на тестовую оплату на 30 дней без автопродления.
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
          <h3>{orderStatus === "paid" ? "Оплата подтверждена" : "Проверяем оплату"}</h3>
          <button className="subtle-link" onClick={checkOrder}>
            Обновить статус
          </button>
        </div>
      )}
      {!a.demo && (
        <OrdersHistory
          periodEnd={
            a.space.subscription.plan_id === "plus-v1" ? a.space.subscription.period_end : null
          }
        />
      )}
      <div className="panel inline-panel">
        <PhoneOff size={23} />
        <div>
          <h3>Телефония</h3>
          <p>
            Оператор для пилота ещё не подключён. Цена тарифов относится к почтовым функциям.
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
// A pending account can only use session and deletion endpoints.
export function PendingDeletion({
  mfa,
  deadline,
  restored,
  logout,
}: {
  mfa: boolean;
  deadline?: number;
  restored: () => Promise<void>;
  logout: () => Promise<void>;
}) {
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  async function restore(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = new FormData(e.currentTarget);
    wait(true);
    fail("");
    try {
      await api("/auth/step-up", "POST", {
        password: form.get("password"),
        code: form.get("code") || null,
      });
      await api("/me/deletion", "DELETE");
      await restored();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <main className="auth">
      <div className="between">
        <Brand />
        <button
          className="pill outline mini"
          disabled={busy}
          onClick={() => logout().catch((e) => fail(e.message))}
        >
          Выйти
        </button>
      </div>
      <div className="auth-core">
        <h1 className="serif">Удаление аккаунта</h1>
        <p className="auth-next">
          {deadline
            ? "Аккаунт будет удалён " + new Date(deadline * 1000).toLocaleString("ru-RU") + "."
            : "Отменить удаление можно в течение семи дней с момента запроса."}{" "}
          Доступ к маскам и письмам приостановлен.
        </p>
        <form onSubmit={restore} className="form">
          <label>
            Подтвердите пароль
            <input
              name="password"
              autoComplete="current-password"
              type="password"
              required
              maxLength={1024}
            />
          </label>
          {mfa && (
            <label>
              Одноразовый код
              <input name="code" autoComplete="one-time-code" maxLength={64} required />
            </label>
          )}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <button type="submit" className="btn primary" disabled={busy}>
            Отменить удаление
          </button>
        </form>
      </div>
    </main>
  );
}
export function Settings(
  a: Actions & {
    login: () => void;
    logout: () => Promise<void>;
    pending: (deadline: number, mfa: boolean) => void;
    design: Design;
    page: Page;
    go: (page: Page) => void;
    importCsv: () => void;
    designPanel: () => void;
  },
) {
  const profile = a.page === "settings",
    security = a.page === "security",
    data = a.page === "data";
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
        if (nextPassword === password)
          throw Error("Новый пароль должен отличаться от текущего.");
        const session = await api<{ csrf_token: string }>("/me/password", "POST", {
          password,
          new_password: nextPassword,
          code: code || null,
        });
        setCsrf(session.csrf_token);
        lockVault();
        setPassword("");
        setNextPassword("");
        setRepeatPassword("");
        setCode("");
        setExtensionRevision((value) => value + 1);
        setResult(
          "Пароль изменён. Остальные сеансы завершены. Если вы пользуетесь расширением, подключите его заново.",
        );
        await refresh();
        return;
      }
      if (mfaToken) {
        const r = await api<{ recovery_codes: string[] }>("/me/mfa/confirm", "POST", {
          token: mfaToken,
          code,
        });
        setMfaToken("");
        setSecret("");
        setCodes(r.recovery_codes);
        setResult("Сохраните одноразовые резервные коды в надёжном месте.");
        await refresh();
        await a.reload();
        return;
      }
      await api("/auth/step-up", "POST", { password, code: code || null });
      setPassword("");
      setCode("");
      if (action === "mfa") {
        if (mfa) {
          await api("/me/mfa", "DELETE");
          setResult("Двухфакторная защита отключена.");
          await a.reload();
        } else {
          const r = await api<{ secret: string; token: string }>("/me/mfa/setup", "POST");
          setSecret(r.secret);
          setMfaToken(r.token);
        }
      }
      if (action === "export") {
        const r = await api<{ id: string; download_token: string }>("/me/exports", "POST");
        const response = await fetch("/api/v1/me/exports/" + r.id + "/download", {
          credentials: "same-origin",
          cache: "no-store",
          headers: { "X-Download-Token": r.download_token },
        });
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
        a.pending(r.purge_after, mfa);
        return;
      }
      await refresh();
    });
  }
  return (
    <div className="inside settings">
      <h1>Настройки</h1>
      <p className="lead">
        {a.demo
          ? "Деморежим. Войдите в аккаунт для настройки защиты."
          : "Профиль, доступ к аккаунту и ваши данные."}
      </p>
      <div className="in-tabs">
        {(
          [
            ["settings", "Профиль"],
            ["security", "Безопасность"],
            ["data", "Данные"],
          ] as const
        ).map(([key, title]) => (
          <button key={key} aria-pressed={a.page === key} onClick={() => a.go(key)}>
            {title}
          </button>
        ))}
      </div>
      <div className="settings-stack">
        {profile && (
          <>
            <article className="box">
              <div className="dash-row">
                <Icon name="CircleUserRound" size={31} />
                <div className="grow">
                  <b>{a.demo ? "Демо-профиль" : a.space.email}</b>
                  <p>{a.demo ? "Примеры в этой вкладке" : "Личный кабинет"}</p>
                </div>
                <button className="demo-chip" onClick={() => a.go("plans")}>
                  {a.space.subscription.name}
                </button>
              </div>
              <div className="dash-row">
                <Icon name="EyeOff" />
                <div className="grow">
                  <b>Скрывать адреса</b>
                  <p>Заменять адреса в списке масок точками</p>
                </div>
                <Switch
                  label="Скрывать адреса"
                  value={a.design.prefs.mask}
                  toggle={() => a.design.set({ mask: !a.design.prefs.mask })}
                />
              </div>
              <div className="dash-row">
                <Icon name="Palette" />
                <div className="grow">
                  <b>Оформление</b>
                  <p>Цвет и набор функций</p>
                </div>
                <button className="app-btn" onClick={a.designPanel}>
                  Выбрать
                </button>
              </div>
              <div className="dash-row">
                <Icon name="KeyRound" />
                <div className="grow">
                  <b>Пароли сайтов</b>
                  <p>Шифрование и мастер-пароль в браузере</p>
                </div>
                <button
                  className="app-btn"
                  onClick={() => (a.demo ? a.login() : setShowVault(true))}
                >
                  Ключ хранилища
                </button>
              </div>
            </article>
            <section className="panel">
              <div className="panel-heading">
                <span className="icon-tile">
                  <Mail />
                </span>
                <div>
                  <h2>Пересылка писем</h2>
                  <p>
                    {a.space.forwarding.outbound_paused
                      ? "Пересылка и ответы временно отключены."
                      : "Письма будут приходить в ваш подтверждённый ящик."}
                  </p>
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
                  {offline ? "Как работает демо" : "Войти и настроить"}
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
          </>
        )}
        {security && (
          <>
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
              </section>
            )}
            <section className="panel">
              <div className="panel-heading">
                <span className="icon-tile">
                  <LockKeyhole />
                </span>
                <div>
                  <h2>Безопасность</h2>
                  <p>{offline ? "Для настройки защиты нужен локальный сервер." : a.demo ? "Доступна после входа в аккаунт." : a.space.email}</p>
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
                    <button
                      className="btn secondary"
                      onClick={() => start("password")}
                      disabled={busy}
                    >
                      <KeyRound size={15} />
                      Сменить пароль
                    </button>
                  )}
                  <button
                    className="btn secondary"
                    onClick={() => run(a.logout)}
                    disabled={busy}
                  >
                    <LogOut size={15} />
                    Выйти из аккаунта
                  </button>
                </div>
              )}
            </section>
          </>
        )}
        {showVault && (
          <Modal title="Ключ хранилища" onClose={() => setShowVault(false)}>
            <VaultAccess settings>
              {() => (
                <p className="muted">
                  Хранилище открыто в этой вкладке на срок до 10 минут. В расширении и на
                  Android настройте разблокировку отдельно.
                </p>
              )}
            </VaultAccess>
          </Modal>
        )}
        {data && (
          <>
            <article className="box">
              <div className="dash-row">
                <Icon name="FileSpreadsheet" />
                <div className="grow">
                  <b>Перенос из Chrome</b>
                  <p>Предпросмотр CSV и проверка повторов</p>
                </div>
                <button className="app-btn" onClick={a.importCsv}>
                  Начать
                </button>
              </div>
            </article>
            <ExtensionSettings key={extensionRevision} demo={a.demo} notify={a.notify} />
            <section className="panel">
              <h2>Управление данными</h2>
              <div className="detail-actions">
                <button className="btn secondary" onClick={() => start("export")}>
                  <Download size={16} />
                  Экспортировать
                </button>
                <button className="btn secondary danger-text" onClick={() => start("delete")}>
                  <Trash2 size={16} />
                  Удалить аккаунт
                </button>
              </div>
            </section>
          </>
        )}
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
                    : "Удаление аккаунта"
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
                      <input
                        type="password"
                        autoComplete="new-password"
                        required
                        minLength={12}
                        maxLength={1024}
                        placeholder="Не менее 12 символов"
                        value={nextPassword}
                        onChange={(e) => setNextPassword(e.target.value)}
                      />
                    </label>
                    <label>
                      Повторите новый пароль
                      <input
                        type="password"
                        autoComplete="new-password"
                        required
                        minLength={12}
                        maxLength={1024}
                        value={repeatPassword}
                        onChange={(e) => setRepeatPassword(e.target.value)}
                      />
                    </label>
                  </>
                )}
                {(mfa || secret) && (
                  <label>
                    {action === "password"
                      ? "Код из приложения или резервный код"
                      : "Одноразовый код"}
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
                {error && (
                  <p className="error" role="alert">
                    {error}
                  </p>
                )}
                <button className="btn primary" disabled={busy}>
                  {busy
                    ? "Подождите…"
                    : action === "password"
                      ? "Сохранить пароль"
                      : "Подтвердить"}
                </button>
              </form>
            )}
          </Modal>
        )}
      </div>
      <div className="row wrap settings-footer">
        {a.demo ? (
          <button className="app-btn" onClick={a.login}>
            {offline ? "О демо" : "Войти в аккаунт"}
          </button>
        ) : (
          !security && (
            <button className="app-btn" onClick={() => run(a.logout)} disabled={busy}>
              Выйти из аккаунта
            </button>
          )
        )}
        <a className="app-btn" href="#site">
          На сайт
        </a>
      </div>
    </div>
  );
}
