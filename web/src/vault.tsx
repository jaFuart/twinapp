import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "./data";
import { VaultAccess, lockVault } from "./vault-access";
import {
  decryptHistory,
  encryptHistory,
  type VaultKey,
  type Entry,
} from "../../extension/vault-crypto.js";

import {parseTotp, siteTotp, type Totp} from "./authenticator";
import {blank,unpackProfile,packProfile,type Wire,type Extras} from "./private-vault";
import {PrivateFields} from "./iris/private-fields";
type Summary=Wire & {fields:Extras};
type Copy = (value: string) => void;

function generatePassword() {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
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
  return "user_" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function SiteCode({ settings, copy, onHide }: { settings: Totp; copy: Copy; onHide: () => void }) {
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
        const result = await siteTotp(settings);
        if (!active) return;
        const expires = requestedAt + result.valid_for_ms;
        setCode(result.code);
        function tick() {
          const left = Math.max(0, Math.ceil((expires - performance.now()) / 1000));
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
  }, [settings, attempt]);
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
              <button type="button" className="subtle-link" onClick={() => copy(code)}>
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
  alias,
  demo,
  suggest,
  cardVersion,
}: {
  cardVersion: number;
  id: string;
  alias: string;
  demo: boolean;
  suggest?: string;
}) {
  return demo ? (
    <p className="notice">
      Войдите в личный кабинет, чтобы сохранить логин, пароль и ключ одноразовых кодов для
      сайта.
    </p>
  ) : (
    <VaultAccess key={id}>
      {(key) => <Vault id={id} alias={alias} vaultKey={key} suggest={suggest} cardVersion={cardVersion} />}
    </VaultAccess>
  );
}

function Vault({
  id,
  alias,
  vaultKey,
  suggest,
  cardVersion,
}: {
  cardVersion: number;
  id: string;
  alias: string;
  vaultKey: VaultKey;
  suggest?: string;
}) {
  const suggested = useRef(false);
  const path = "/identities/" + encodeURIComponent(id) + "/vault";
  const container = useRef<HTMLElement>(null);
  // Bind a draft to the site the user saw when they opened the editor.
  const [editVersion, setEditVersion] = useState(cardVersion);
  const [meta, setMeta] = useState<Summary | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [reload, setReload] = useState(0);
  const [conflict, setConflict] = useState(false);
  const [editing, setEditing] = useState(false);
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [secret, setSecret] = useState("");
  const [extras,setExtras]=useState<Extras>(blank);
  const [removePassword, setRemovePassword] = useState(false);
  const [removeTotp, setRemoveTotp] = useState(false);
  const [visibleDraft, setVisibleDraft] = useState(false);
  const [revealed, setRevealed] = useState("");
  const [history, setHistory] = useState<Entry[] | null>(null);
  const [codeOpen, setCodeOpen] = useState(false);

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
      setStatus("Скопируйте выделенное значение через меню браузера или Ctrl+C.");
    }
  }
  function hideValues() {
    setRevealed("");
    setHistory(null);
    setCodeOpen(false);
  }
  function forgetDraft() {
    setLogin("");
    setExtras(blank());
    setPassword("");
    setSecret("");
    setRemovePassword(false);
    setRemoveTotp(false);
    setVisibleDraft(false);
  }
  function handleError(reason: unknown) {
    if (reason instanceof ApiError && reason.code === "STEP_UP_REQUIRED") {
      lockVault();
    } else {
      setError((reason as Error).message);
      if (reason instanceof ApiError && reason.code === "VERSION_CONFLICT") setConflict(true);
    }
  }
  useEffect(() => {
    let alive = true;
    api<Wire>(path)
      .then(row=>unpackProfile(vaultKey,id,alias,row))
      .then((value) => {
        if (alive) {
          setMeta(value);
          if (
            suggest !== undefined &&
            !suggested.current &&
            !value.fields_box &&
            !value.username &&
            !value.password_count &&
            !value.box &&
            !value.has_totp
          ) {
            suggested.current = true;
            setEditVersion(cardVersion);
            setLogin(suggest);
            if (suggest) setPassword(generatePassword());
            setEditing(true);
          }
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
  function startEditing() {
    if (!meta) return;
    hideValues();
    forgetDraft();
    setEditVersion(cardVersion);
    setLogin(meta.username);
    setExtras(meta.fields);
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
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const entries = await decryptHistory(vaultKey, id, meta.version, meta.box);
      if (password.includes("\0")) throw new Error("Недопустимый символ в пароле.");
      const changed = !!password && entries[0]?.value !== password;
      if (changed) {
        entries.unshift({value: password, set_at: Math.floor(Date.now()/1000)});
        entries.splice(5);
      }
      const fields={...extras,totp:removeTotp?null:secret.trim()?parseTotp(secret):meta.fields.totp};
      const patch=await packProfile(vaultKey,id,meta.version,login.trim(),alias,fields);
      const box = !removePassword && entries.length ? await encryptHistory(vaultKey,id,meta.version+1,entries) : null;
      const value=await api<Wire>("/identities/"+id+"/private-vault","PATCH",{...patch,box,card_version:editVersion});
      setMeta(await unpackProfile(vaultKey,id,alias,value));
      setEditing(false);
      forgetDraft();
      window.dispatchEvent(new Event("twin-vault-changed"));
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
      const current = await unpackProfile(vaultKey,id,alias,await api<Wire>(path));
      const entries = await decryptHistory(vaultKey, id, current.version, current.box);
      setMeta(current);
      if (field === "history") setHistory(entries);
      else setRevealed(entries[0]?.value ?? "");
    } catch (reason) {
      handleError(reason);
    } finally {
      setBusy(false);
    }
  }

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
        <PrivateFields data={extras} change={setExtras}/>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="vault-actions">
          <button className="btn primary" disabled={busy || conflict}>
            Сохранить данные
          </button>
          <button className="btn secondary" type="button" disabled={busy} onClick={discard}>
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
          <button type="button" className="subtle-link" onClick={() => copy(meta.username)}>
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
                onClick={() => (revealed ? hideValues() : void reveal("password"))}
              >
                {revealed ? "Скрыть пароль" : "Показать пароль"}
              </button>
              {revealed && (
                <button type="button" className="subtle-link" onClick={() => copy(revealed)}>
                  Скопировать пароль
                </button>
              )}
              <button
                type="button"
                className="subtle-link"
                disabled={busy}
                onClick={() => (history ? hideValues() : void reveal("history"))}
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
        {codeOpen && meta.fields.totp ? (
          <SiteCode settings={meta.fields.totp} copy={copy} onHide={() => setCodeOpen(false)} />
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
      <PrivateFields data={meta.fields}/>
      {status && <p role="status">{status}</p>}
      <button type="button" className="btn secondary" disabled={busy} onClick={startEditing}>
        {meta.version ? "Изменить данные" : "Добавить данные"}
      </button>
    </section>
  );
}
