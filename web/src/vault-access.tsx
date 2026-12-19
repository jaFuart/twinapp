import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { KeyRound, LockKeyhole } from "lucide-react";
import { upgradePrivate } from "./private-vault";
import { api, ApiError } from "./data";
import {
  prepareUnlock,
  savedKey,
  storageKey,
  type UnlockMode,
} from "./local-key";
import {
  generateVaultKey,
  encryptHistory,
  decryptHistory,
  type VaultKey,
  type Entry,
} from "../../extension/vault-crypto.js";
import "./vault.css";

type Config = { key_id: string | null; legacy_count: number };
type Previous = { id: string; version: number; passwords: Entry[] };
const route = "/vault/key";
let active: VaultKey | undefined;
let expires = 0;
let timer: number | undefined;
const lockEvent = "ukrytie-vault-lock";

export function lockVault() {
  window.clearTimeout(timer);
  active = undefined;
  expires = 0;
  window.dispatchEvent(new Event(lockEvent));
}

window.addEventListener("pagehide", lockVault);
window.addEventListener("storage", (event) => {
  if (active && (!event.key || event.key === storageKey(active.keyId)))
    lockVault();
});
document.addEventListener("visibilitychange", () => {
  if (active && Date.now() >= expires) lockVault();
});

async function saveSetup(key: VaultKey, config: Config) {
  const items = [];
  if (config.legacy_count) {
    const { legacy } = await api<{ legacy: Previous[] }>(
      route + "/legacy",
      "POST",
      {},
    );
    if (legacy.length !== config.legacy_count)
      throw new Error("Список изменился. Откройте хранилище заново.");
    for (const { id, version, passwords } of legacy) {
      const box = await encryptHistory(key, id, version + 1, passwords);
      const checked = await decryptHistory(key, id, version + 1, box);
      if (JSON.stringify(checked) !== JSON.stringify(passwords))
        throw new Error("Не удалось проверить перенос истории.");
      items.push({ id, version, box });
    }
  }
  const result = await api<{ key_id: string }>(route, "POST", {
    key_id: key.keyId,
    items,
  });
  if (result.key_id !== key.keyId) throw new Error("Проверьте ключ хранилища.");
}

async function enable(key: VaultKey, config: Config) {
  try {
    await saveSetup(key, config);
  } catch (reason) {
    // A committed migration closes the legacy endpoint even if its response was lost.
    if (
      reason instanceof ApiError &&
      (reason.status === 0 ||
        reason.status >= 500 ||
        reason.code === "VERSION_CONFLICT")
    ) {
      const latest = await api<Config>(route);
      if (latest.key_id === key.keyId) return;
      if (latest.key_id)
        throw new ApiError(
          409,
          "Хранилище уже настроено в другой вкладке. Введите ключ, сохранённый при настройке.",
          "KEY_ALREADY_SET",
        );
    }
    throw reason;
  }
}

export function VaultAccess({
  children,
  settings = false,
}: {
  children: (key: VaultKey) => ReactNode;
  settings?: boolean;
}) {
  const [config, setConfig] = useState<Config>();
  const [key, setKey] = useState<VaultKey>();
  const [account, setAccount] = useState(false);
  const [password, setPassword] = useState("");
  const [factor, setFactor] = useState("");
  const [generated, setGenerated] = useState("");
  const [input, setInput] = useState("");
  const [record, setRecord] = useState<string | null>(null);
  const [mode, setMode] = useState<UnlockMode>("key");
  const [master, setMaster] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [managing, setManaging] = useState(false);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const generation = useRef(0);

  function switchMode(next: UnlockMode) {
    setMode(next);
    setInput("");
    setMaster("");
    setConfirmation("");
    setError("");
    setNotice("");
  }

  function configure(value: Config) {
    const local = savedKey(value.key_id);
    setConfig(value);
    setRecord(local);
    setMode(local !== null ? "master" : "key");
  }

  function failed(reason: unknown) {
    if (reason instanceof ApiError && reason.code === "STEP_UP_REQUIRED") {
      setAccount(true);
      setInput("");
      setGenerated("");
      setCopied(false);
      setConfig(undefined);
      setManaging(false);
      setKey(undefined);
    } else {
      if (reason instanceof ApiError && reason.code === "KEY_ALREADY_SET") {
        setConfig(undefined);
        setGenerated("");
        setCopied(false);
        setReload((n) => n + 1);
      }
      setError((reason as Error).message);
    }
  }

  useEffect(() => {
    const ticket = ++generation.current;
    function reset() {
      generation.current++;
      switchMode("key");
      setManaging(false);
      setRecord(null);
      setKey(undefined);
      setConfig(undefined);
      setAccount(false);
      setInput("");
      setGenerated("");
      setPassword("");
      setFactor("");
      setError("");
      setBusy(false);
      setCopied(false);
      setReload((n) => n + 1);
    }
    window.addEventListener(lockEvent, reset);
    api<Config>(route)
      .then((value) => {
        if (ticket !== generation.current) return;
        configure(value);
        if (active && active.keyId === value.key_id && Date.now() < expires)
          setKey(active);
      })
      .catch((reason) => {
        if (ticket === generation.current) failed(reason);
      });
    return () => {
      generation.current++;
      window.removeEventListener(lockEvent, reset);
    };
  }, [reload]);

  useEffect(() => {
    if (!config?.key_id || key) return;
    const name = storageKey(config.key_id);
    function changed(event: StorageEvent) {
      if (!event.key || event.key === name) lockVault();
    }
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [config, key]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const ticket = generation.current;
    setError("");
    setBusy(true);
    try {
      if (account) {
        await api("/auth/step-up", "POST", { password, code: factor || null });
        if (ticket === generation.current) {
          setAccount(false);
          setReload((n) => n + 1);
        }
        return;
      }
      if (!config) return;
      if (!config.key_id && (!generated || input.trim() !== generated))
        throw new Error(
          "Копия не совпадает с созданным ключом. Проверьте все 43 символа.",
        );
      const { vault: next, commit } = await prepareUnlock(
        mode,
        config.key_id,
        record,
        input,
        master,
        confirmation,
      );
      if (ticket !== generation.current) return;
      if (!config.key_id) await enable(next, config);
      if (ticket !== generation.current) return;
      await upgradePrivate(next, () => ticket === generation.current);
      if (ticket !== generation.current) return;
      const warning = commit?.();
      if (commit || !config.key_id) {
        configure({ key_id: next.keyId, legacy_count: 0 });
      }
      setNotice(warning || "");
      setManaging(false);
      window.clearTimeout(timer);
      active = next;
      expires = Date.now() + 600000;
      timer = window.setTimeout(lockVault, 600000);
      setKey(next);
      setGenerated("");
    } catch (reason) {
      if (ticket === generation.current) failed(reason);
    } finally {
      if (ticket === generation.current) {
        setBusy(false);
        setInput("");
        setMaster("");
        setConfirmation("");
        setPassword("");
        setFactor("");
      }
    }
  }

  if (key && !managing)
    return (
      <>
        <div className="vault-unlocked">
          <LockKeyhole size={16} aria-hidden /> Пароли шифруются на устройстве
          <button type="button" className="subtle-link" onClick={lockVault}>
            Заблокировать
          </button>
        </div>
        {notice && (
          <p className="notice" role="alert">
            {notice}
          </p>
        )}
        {settings && (
          <div className="vault-management">
            <p>
              {record !== null
                ? "В этом браузере включена разблокировка мастер-паролем."
                : "На личном компьютере можно открывать хранилище мастер-паролем."}
            </p>
            <button
              type="button"
              className="subtle-link"
              onClick={() => {
                switchMode("set");
                setManaging(true);
              }}
            >
              {record !== null
                ? "Изменить мастер-пароль"
                : "Настроить мастер-пароль"}
            </button>
            {record !== null && (
              <button
                type="button"
                className="subtle-link"
                onClick={() => {
                  switchMode("remove");
                  setManaging(true);
                }}
              >
                Отключить мастер-пароль
              </button>
            )}
          </div>
        )}
        {children(key)}
      </>
    );
  const setup = config?.key_id === null;
  return (
    <form
      key={account ? "account" : "local"}
      onSubmit={submit}
      autoComplete="off"
      className="form vault-area"
    >
      {account ? (
        <>
          <h3>Подтвердите вход в Твин</h3>
          <label>
            Пароль от Твина
            <input
              required
              autoComplete="current-password"
              type="password"
              maxLength={1024}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          <label>
            Код MFA, если включён
            <input
              autoComplete="one-time-code"
              maxLength={64}
              value={factor}
              onChange={(event) => setFactor(event.target.value)}
            />
          </label>
          <button className="btn primary" disabled={busy}>
            Открыть данные
          </button>
        </>
      ) : config ? (
        <>
          {!managing && <p className="master-note">При первом открытии Твин перенесёт логины, заметки и ключи кодов сайтов под защиту вашего ключа. Обновите расширение и Android для входа с этими карточками.</p>}
          <h3>
            {setup
              ? "Создайте ключ хранилища"
              : mode === "remove"
                ? "Отключение мастер-пароля"
                : managing
                  ? "Настройка мастер-пароля"
                  : "Откройте хранилище"}
          </h3>
          {setup ? (
            <>
              <p>
                Браузер создаст один ключ для паролей всех сайтов. Сохраните его
                отдельно. При потере ключа даже сброс пароля аккаунта не вернёт
                доступ.
              </p>
              {config.legacy_count > 0 && (
                <p className="notice">
                  Карточек для переноса — {config.legacy_count}. После
                  подтверждения браузер получит прежние пароли с сервера и
                  зашифрует их вместе с историей. Старые резервные копии
                  сохраняют прежнюю защиту.
                </p>
              )}
              {!generated ? (
                <button
                  type="button"
                  className="btn primary"
                  onClick={() => {
                    if (!globalThis.crypto?.subtle)
                      setError("Откройте кабинет через HTTPS или localhost.");
                    else setGenerated(generateVaultKey());
                  }}
                >
                  <KeyRound size={16} /> Создать ключ
                </button>
              ) : (
                <>
                  <code className="vault-key">{generated}</code>
                  <button
                    type="button"
                    className="subtle-link"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(generated);
                        setCopied(true);
                      } catch {
                        setError("Выделите ключ и скопируйте его вручную.");
                      }
                    }}
                  >
                    {copied ? "Ключ скопирован" : "Скопировать ключ"}
                  </button>
                </>
              )}
            </>
          ) : mode === "master" ? (
            <p>
              Введите мастер-пароль этого браузера. Хранилище откроется на 10
              минут.
            </p>
          ) : mode === "remove" ? (
            <p>
              Подтвердите, что ключ у вас сохранился. Зашифрованная копия будет
              удалена только из этого браузера. Карточки сохранятся.
            </p>
          ) : (
            <p>
              Введите сохранённый ключ из 43 символов.
              {mode === "key" &&
                " Он останется в памяти этой вкладки до 10 минут."}
            </p>
          )}
          {(!setup || generated) && (
            <>
              {mode !== "master" && (
                <label>
                  {setup
                    ? "Вставьте сохранённую копию ключа"
                    : "Ключ хранилища"}
                  <input
                    required
                    type="password"
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    disabled={busy}
                    value={input}
                    onChange={(event) => setInput(event.target.value)}
                  />
                </label>
              )}
              {!managing && (mode === "key" || mode === "set") && (
                <label className="check vault-check">
                  <input
                    type="checkbox"
                    checked={mode === "set"}
                    disabled={busy}
                    onChange={(event) => {
                      setMode(event.target.checked ? "set" : "key");
                      setMaster("");
                      setConfirmation("");
                      setError("");
                    }}
                  />
                  {record !== null
                    ? "Заменить мастер-пароль"
                    : "Включить мастер-пароль в этом браузере"}
                </label>
              )}
              {mode === "set" && (
                <p className="master-note">
                  Выберите отдельную фразу от 12 до 256 символов. Не используйте
                  пароль аккаунта. Зашифрованная копия ключа останется в этом
                  браузере даже после выхода. Сохраните исходный ключ отдельно.
                </p>
              )}
              {(mode === "set" || mode === "master") && (
                <label>
                  {mode === "master" ? "Мастер-пароль" : "Новый мастер-пароль"}
                  <input
                    type="password"
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    maxLength={512}
                    disabled={busy}
                    value={master}
                    onChange={(event) => setMaster(event.target.value)}
                  />
                </label>
              )}
              {mode === "set" && (
                <label>
                  Повторите мастер-пароль
                  <input
                    type="password"
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    maxLength={512}
                    disabled={busy}
                    value={confirmation}
                    onChange={(event) => setConfirmation(event.target.value)}
                  />
                </label>
              )}
              <button
                className="btn primary"
                disabled={busy || (mode !== "master" && !input.trim())}
              >
                {busy
                  ? "Проверяем…"
                  : mode === "remove"
                    ? "Удалить локальную копию"
                    : mode === "set" && !setup
                      ? "Сохранить мастер-пароль"
                      : !setup
                        ? "Разблокировать"
                        : config.legacy_count
                          ? "Зашифровать и перенести"
                          : "Включить шифрование"}
              </button>
              {managing ? (
                <button
                  type="button"
                  className="subtle-link"
                  disabled={busy}
                  onClick={() => {
                    switchMode(record !== null ? "master" : "key");
                    setManaging(false);
                  }}
                >
                  Отмена
                </button>
              ) : (
                record !== null && (
                  <button
                    type="button"
                    className="subtle-link"
                    disabled={busy}
                    onClick={() =>
                      switchMode(mode === "master" ? "key" : "master")
                    }
                  >
                    {mode === "master"
                      ? "Ввести ключ хранилища"
                      : "Ввести мастер-пароль"}
                  </button>
                )
              )}
            </>
          )}
        </>
      ) : error ? (
        <button type="button" className="btn secondary" onClick={lockVault}>
          Повторить
        </button>
      ) : (
        <p className="muted">Проверяем доступ…</p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
