import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "./data";
import "./vault.css";

type Summary = {
  version: number;
  username: string;
  password_count: number;
  has_totp: boolean;
};
type Entry = { value: string; set_at: number };
type Patch = {
  version: number;
  username?: string;
  password?: string | null;
  totp_secret?: string | null;
};
type Copy = (value: string) => void;

function generatePassword() {
  const alphabet =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  for (;;) {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    const candidate = Array.from(bytes, (b) => alphabet[b & 63]).join("");
    if (
      /[A-Z]/.test(candidate) &&
      /[a-z]/.test(candidate) &&
      /[0-9]/.test(candidate) &&
      /[-_]/.test(candidate)
    ) {
      return candidate;
    }
  }
}

function generateUsername() {
  const bytes = crypto.getRandomValues(new Uint8Array(6));
  return (
    "user_" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")
  );
}

function SiteCode({
  path,
  copy,
  onHide,
}: {
  path: string;
  copy: Copy;
  onHide: () => void;
}) {
  const [code, setCode] = useState("");
  const [remaining, setRemaining] = useState(0);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof window.setInterval> | undefined;
    async function refresh() {
      const requestedAt = performance.now();
      try {
        const result = await api<{ code: string; valid_for_ms: number }>(
          path + "/reveal",
          "POST",
          { field: "code" },
        );
        if (!active) return;
        const expires = requestedAt + result.valid_for_ms;
        setCode(result.code);
        function tick() {
          const left = Math.max(
            0,
            Math.ceil((expires - performance.now()) / 1000),
          );
          setRemaining(left);
          if (!left) {
            window.clearInterval(timer);
            setCode("");
            setAttempt((n) => n + 1);
          }
        }
        timer = window.setInterval(tick, 250);
        tick();
      } catch (reason) {
        if (active) setError((reason as Error).message);
      }
    }
    void refresh();
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [path, attempt]);
  return (
    <div className="vault-value">
      {error ? (
        <span role="alert">{error}</span>
      ) : (
        <>
          <output data-copy-source aria-label="Одноразовый код сайта">
            {code || "…"}
          </output>
          {code && (
            <>
              <small>Ещё {remaining} с</small>
              <button
                type="button"
                className="subtle-link"
                onClick={() => copy(code)}
              >
                Скопировать код
              </button>
            </>
          )}
        </>
      )}
      <button type="button" className="subtle-link" onClick={onHide}>
        Скрыть код
      </button>
    </div>
  );
}

export function IdentityCredentials({
  id,
  demo,
}: {
  id: string;
  demo: boolean;
}) {
  return demo ? (
    <p className="notice">
      Войдите в личный кабинет, чтобы сохранить логин, пароль и ключ одноразовых
      кодов для сайта.
    </p>
  ) : (
    <Vault key={id} path={"/identities/" + encodeURIComponent(id) + "/vault"} />
  );
}

function Vault({ path }: { path: string }) {
  const container = useRef<HTMLElement>(null);
  const [meta, setMeta] = useState<Summary | null>(null);
  const [locked, setLocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [reload, setReload] = useState(0);
  const [conflict, setConflict] = useState(false);
  const [editing, setEditing] = useState(false);
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [secret, setSecret] = useState("");
  const [removePassword, setRemovePassword] = useState(false);
  const [removeTotp, setRemoveTotp] = useState(false);
  const [visibleDraft, setVisibleDraft] = useState(false);
  const [revealed, setRevealed] = useState("");
  const [history, setHistory] = useState<Entry[] | null>(null);
  const [codeOpen, setCodeOpen] = useState(false);
  const [unlockPassword, setUnlockPassword] = useState("");
  const [factor, setFactor] = useState("");

  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setStatus("Скопировано в буфер обмена");
    } catch {
      const field = Array.from(
        container.current?.querySelectorAll("[data-copy-source]") || [],
      ).find((node) => node.textContent === value);
      const selection = window.getSelection();
      if (field && selection) {
        const range = document.createRange();
        range.selectNodeContents(field);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      setStatus(
        "Скопируйте выделенное значение через меню браузера или Ctrl+C.",
      );
    }
  }
  function hideValues() {
    setRevealed("");
    setHistory(null);
    setCodeOpen(false);
  }
  function forgetDraft() {
    setLogin("");
    setPassword("");
    setSecret("");
    setRemovePassword(false);
    setRemoveTotp(false);
    setVisibleDraft(false);
  }
  function handleError(reason: unknown) {
    if (reason instanceof ApiError && reason.code === "STEP_UP_REQUIRED") {
      hideValues();
      setEditing(false);
      forgetDraft();
      setMeta(null);
      setLocked(true);
    } else {
      setError((reason as Error).message);
      if (reason instanceof ApiError && reason.code === "VERSION_CONFLICT")
        setConflict(true);
    }
  }
  useEffect(() => {
    let alive = true;
    api<Summary>(path)
      .then((value) => {
        if (alive) {
          setMeta(value);
          setLocked(false);
        }
      })
      .catch((reason) => {
        if (alive) handleError(reason);
      });
    return () => {
      alive = false;
    };
  }, [path, reload]);
  useEffect(() => {
    if (!revealed && !history && !codeOpen) return;
    const timer = window.setTimeout(hideValues, 60000);
    function onHidden() {
      if (document.hidden) hideValues();
    }
    document.addEventListener("visibilitychange", onHidden);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onHidden);
    };
  }, [revealed, history, codeOpen]);
  async function unlock(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/auth/step-up", "POST", {
        password: unlockPassword,
        code: factor || null,
      });
      setMeta(await api<Summary>(path));
      setLocked(false);
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
      setUnlockPassword("");
      setFactor("");
    }
  }
  function startEditing() {
    if (!meta) return;
    hideValues();
    forgetDraft();
    setLogin(meta.username);
    setEditing(true);
    setStatus("");
    setError("");
  }
  function discard() {
    forgetDraft();
    setEditing(false);
    setConflict(false);
    setError("");
    setStatus("");
    setMeta(null);
    setReload((n) => n + 1);
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy || !meta || conflict) return;
    const patch: Patch = { version: meta.version };
    if (login.trim() !== meta.username) patch.username = login.trim();
    if (removePassword || password)
      patch.password = removePassword ? null : password;
    if (removeTotp || secret.trim())
      patch.totp_secret = removeTotp ? null : secret.trim();
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const value = await api<Summary>(path, "PATCH", patch);
      setMeta(value);
      setEditing(false);
      forgetDraft();
      setStatus("Данные для входа сохранены");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }
  async function reveal(field: "history" | "password") {
    if (busy) return;
    setBusy(true);
    setError("");
    setStatus("");
    hideValues();
    try {
      if (field === "history")
        setHistory(
          (await api<{ items: Entry[] }>(path + "/reveal", "POST", { field }))
            .items,
        );
      else
        setRevealed(
          (await api<{ password: string }>(path + "/reveal", "POST", { field }))
            .password,
        );
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

  if (locked)
    return (
      <form className="form vault-area" onSubmit={unlock}>
        <h3>Данные для входа</h3>
        <p className="muted">
          Подтвердите вход в Укрытие, чтобы открыть данные сайта.
        </p>
        <label>
          Пароль от Укрытия
          <input
            required
            autoComplete="current-password"
            type="password"
            maxLength={1024}
            value={unlockPassword}
            onChange={(e) => setUnlockPassword(e.target.value)}
          />
        </label>
        <label>
          Код MFA, если включён
          <input
            autoComplete="one-time-code"
            maxLength={64}
            value={factor}
            onChange={(e) => setFactor(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="btn primary" disabled={busy}>
          Открыть данные
        </button>
      </form>
    );
  if (!meta)
    return (
      <div className="vault-area">
        {error ? (
          <>
            <p role="alert" className="error">
              {error}
            </p>
            <button className="btn secondary" onClick={discard}>
              Повторить
            </button>
          </>
        ) : (
          <p className="muted" role="status">
            Загружаем данные…
          </p>
        )}
      </div>
    );
  if (editing)
    return (
      <form className="form vault-area" onSubmit={save} autoComplete="off">
        <h3>Данные для входа</h3>
        <label>
          Логин на сайте
          <input
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            value={login}
            maxLength={254}
            onChange={(e) => setLogin(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="subtle-link"
          onClick={() => setLogin(generateUsername())}
        >
          Сгенерировать логин
        </button>
        <label>
          {meta.password_count ? "Новый пароль сайта" : "Пароль сайта"}
          <input
            autoComplete="new-password"
            type={visibleDraft ? "text" : "password"}
            spellCheck={false}
            maxLength={1024}
            disabled={removePassword}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <div className="vault-actions">
          <button
            type="button"
            className="subtle-link"
            disabled={removePassword}
            onClick={() => setPassword(generatePassword())}
          >
            Сгенерировать пароль
          </button>
          {password && !removePassword && (
            <button
              type="button"
              className="subtle-link"
              onClick={() => setVisibleDraft(!visibleDraft)}
            >
              {visibleDraft ? "Скрыть пароль" : "Показать пароль"}
            </button>
          )}
        </div>
        {!!meta.password_count && (
          <label className="vault-check">
            <input
              type="checkbox"
              checked={removePassword}
              onChange={(e) => setRemovePassword(e.target.checked)}
            />
            Удалить пароль и его историю
          </label>
        )}
        <label>
          {meta.has_totp ? "Новый ключ TOTP сайта" : "Ключ TOTP сайта"}
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            maxLength={2048}
            disabled={removeTotp}
            placeholder="Ключ Base32 или ссылка otpauth://totp"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
        </label>
        {meta.has_totp && (
          <label className="vault-check">
            <input
              type="checkbox"
              checked={removeTotp}
              onChange={(e) => setRemoveTotp(e.target.checked)}
            />
            Удалить ключ одноразовых кодов
          </label>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="vault-actions">
          <button className="btn primary" disabled={busy || conflict}>
            Сохранить данные
          </button>
          <button
            className="btn secondary"
            type="button"
            disabled={busy}
            onClick={discard}
          >
            {conflict ? "Загрузить сохранённую версию" : "Отмена"}
          </button>
        </div>
      </form>
    );
  return (
    <section className="vault-area" ref={container}>
      <h3>Данные для входа</h3>
      <div className="vault-field">
        <strong>Логин</strong>
        <span data-copy-source>{meta.username || "Пока нет"}</span>
        {meta.username && (
          <button
            type="button"
            className="subtle-link"
            onClick={() => copy(meta.username)}
          >
            Скопировать логин
          </button>
        )}
      </div>
      <div className="vault-field">
        <strong>Пароль сайта</strong>
        {meta.password_count ? (
          <>
            <code data-copy-source>{revealed || "••••••••"}</code>
            <div className="vault-actions">
              <button
                type="button"
                className="subtle-link"
                disabled={busy}
                onClick={() =>
                  revealed ? hideValues() : void reveal("password")
                }
              >
                {revealed ? "Скрыть пароль" : "Показать пароль"}
              </button>
              {revealed && (
                <button
                  type="button"
                  className="subtle-link"
                  onClick={() => copy(revealed)}
                >
                  Скопировать пароль
                </button>
              )}
              <button
                type="button"
                className="subtle-link"
                disabled={busy}
                onClick={() =>
                  history ? hideValues() : void reveal("history")
                }
              >
                {history ? "Скрыть историю" : "История паролей"}
              </button>
            </div>
            {history && (
              <ol className="vault-history" aria-label="История паролей">
                {history.map((item, index) => (
                  <li key={index}>
                    <small>
                      {index === 0 ? "Текущий" : "Предыдущий"} ·{" "}
                      {new Date(item.set_at * 1000).toLocaleString("ru-RU")}
                    </small>
                    <code>{item.value}</code>
                  </li>
                ))}
              </ol>
            )}
          </>
        ) : (
          <span>Пока нет</span>
        )}
      </div>
      <div className="vault-field">
        <strong>Одноразовый код сайта</strong>
        {codeOpen ? (
          <SiteCode path={path} copy={copy} onHide={() => setCodeOpen(false)} />
        ) : meta.has_totp ? (
          <button
            className="subtle-link"
            type="button"
            onClick={() => {
              hideValues();
              setCodeOpen(true);
            }}
          >
            Показать код
          </button>
        ) : (
          <span>Ключ пока не добавлен</span>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {status && <p role="status">{status}</p>}
      <button
        type="button"
        className="btn secondary"
        disabled={busy}
        onClick={startEditing}
      >
        {meta.version ? "Изменить данные" : "Добавить данные"}
      </button>
    </section>
  );
}
