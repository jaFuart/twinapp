import { useEffect, useRef, useState } from "react";
import { ShieldCheck, ShieldAlert } from "lucide-react";
import { api, ApiError, type Identity, type Space } from "../data";
import { VaultAccess, lockVault } from "../vault-access";
import { privateIndex } from "../private-vault";
import { checkPasswords, type CheckInput, type CheckResult } from "../security-check";
import { decryptHistory, type VaultKey } from "../../../extension/vault-crypto.js";
import { Icon, ServiceLogo } from "./parts";
type Props = { space: Space; openCard: (c: Identity) => void };
type Device = { id: string; name: string; last_seen_at: number; current: boolean };

export function Protection({ space }: { space: Space }) {
  const [devices, setDevices] = useState<Device[]>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    api<{ items: Device[] }>("/me/sessions")
      .then((x) => {
        if (live) setDevices(x.items);
      })
      .catch(() => {
        if (live) setError(true);
      });
    return () => {
      live = false;
    };
  }, [space.userId]);
  const pending = space.messages.filter((m) => m.state === "request").length;
  const checks = [
    {
      done: space.mfa,
      label: space.mfa
        ? "Вход подтверждается вторым фактором"
        : "Включите двухфакторную защиту",
      link: "security",
      hint: "Дополнительная проверка при входе в Твин.",
    },
    {
      done: space.privateVault,
      label: space.privateVault
        ? "Личные поля шифруются на устройстве"
        : "Откройте хранилище для защиты личных полей",
      hint: "Защищаются логины, пароли, заметки и ключи кодов сайтов.",
      link: "settings",
    },
  ];
  const passed = checks.filter((i) => i.done).length;
  return (
    <article className="box">
      <div className="between wrap">
        <h2>Защита аккаунта</h2>
        <span className="demo-chip">
          {passed} из {checks.length} настроек включено
        </span>
      </div>
      {checks.map((i) => (
        <a key={i.link} className="dash-row" href={"#app/" + i.link}>
          {i.done ? <ShieldCheck color="var(--accent)" /> : <ShieldAlert />}
          <div className="grow">
            <b>{i.label}</b>
            <p>{i.hint}</p>
          </div>
          <Icon name="ChevronRight" />
        </a>
      ))}
      <a className="dash-row" href="#app/watch">
        <Icon name="KeyRound" />
        <div className="grow">
          <b>Проверить пароли сайтов</b>
          <p>Повторы, слабые комбинации и известные утечки.</p>
        </div>
        <Icon name="ChevronRight" />
      </a>
      {pending > 0 && (
        <a className="dash-row" href="#app/inbox/request">
          <Icon name="MailWarning" />
          <div className="grow">
            <b>Запросы от новых отправителей · {pending}</b>
            <p>Проверьте адреса перед открытием вложений.</p>
          </div>
          <Icon name="ChevronRight" />
        </a>
      )}
      <a href="#app/security" className="dash-row">
        <Icon name="LockKeyhole" />
        <div className="grow">
          <b>
            {devices
              ? "Активные сеансы · " + devices.length
              : error
                ? "Не удалось обновить сеансы"
                : "Проверяем сеансы…"}
          </b>
          <p>
            {devices
              ?.filter((x) => !x.current)
              .slice(0, 3)
              .map((x) => x.name)
              .join(" · ") || "Откройте список устройств и завершите незнакомые сеансы."}
          </p>
        </div>
        <Icon name="ChevronRight" />
      </a>
    </article>
  );
}

export function PasswordMonitor(props: Props) {
  return (
    <div className="inside">
      <h1>Проверка паролей</h1>
      <p className="lead">
        Откройте хранилище для проверки текущих паролей на этом устройстве.
      </p>
      <div className="box">
        <VaultAccess>{(key) => <Audit {...props} vault={key} />}</VaultAccess>
      </div>
    </div>
  );
}
function Audit({ space, openCard, vault }: Props & { vault: VaultKey }) {
  const [online, setOnline] = useState(false),
    [busy, setBusy] = useState(false),
    [progress, setProgress] = useState("");
  const [result, setResult] = useState<CheckResult>(),
    [error, setError] = useState("");
  const action = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => action.current?.abort(), []);
  useEffect(() => {
    function invalidate() {
      action.current?.abort();
      setResult(undefined);
    }
    window.addEventListener("twin-vault-changed", invalidate);
    return () => window.removeEventListener("twin-vault-changed", invalidate);
  }, []);
  async function run() {
    if (busy) return;
    const controller = new AbortController();
    action.current = controller;
    setError("");
    setResult(undefined);
    setBusy(true);
    setProgress("");
    const rows: CheckInput[] = [];
    try {
      const data = await privateIndex();
      for (const row of data.items) {
        controller.signal.throwIfAborted();
        if (!row.box) continue;
        const current = await decryptHistory(vault, row.id, row.version, row.box);
        rows.push({ id: row.id, password: current[0].value });
      }
      const report = await checkPasswords(rows, online, controller.signal, (i, n) =>
        setProgress(i + " из " + n),
      );
      if (!controller.signal.aborted) setResult(report);
    } catch (e) {
      if (e instanceof ApiError && e.code === "STEP_UP_REQUIRED") lockVault();
      else if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      rows.length = 0;
      setBusy(false);
    }
  }
  return (
    <div className="twin-audit">
      <label className="twin-check">
        <input
          type="checkbox"
          checked={online}
          disabled={busy}
          onChange={(e) => {
            setOnline(e.target.checked);
            setResult(undefined);
          }}
        />
        Проверить и по базе Pwned Passwords
      </label>
      <p className="subtle">
        По умолчанию поиск повторов и слабых паролей выполняется локально. При выборе внешней
        проверки сервис получит первые пять символов хеша и IP устройства. Совпадение не
        указывает, какой сайт мог допустить утечку.
      </p>
      <div className="row wrap">
        <button className="app-btn dark" disabled={busy} onClick={run}>
          {busy ? "Проверяем… " + progress : "Проверить пароли"}
        </button>
        {busy && (
          <button className="app-btn" onClick={() => action.current?.abort()}>
            Остановить
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <div role="status">
          <div className="between wrap">
            <h2>Результат проверки</h2>
            <span className="demo-chip">Проверено · {result.total}</span>
          </div>
          {!!result.unavailable && (
            <p className="notice">
              База утечек недоступна для части записей ({result.unavailable}). Повторите
              проверку позже.
            </p>
          )}
          {result.total === 0 ? (
            <p className="lead">В хранилище ещё нет паролей сайтов.</p>
          ) : (
            <p className="lead">
              {result.issues.length
                ? "Рекомендуем сменить пароли · " + result.issues.length
                : result.unavailable
                  ? "Локально слабых паролей и повторов не найдено."
                  : "Выбранные проверки не выявили проблем."}
            </p>
          )}
          {result.issues.map((f) => {
            const c = space.identities.find((x) => x.id === f.id);
            return c ? (
              <button className="dash-row" key={f.id} onClick={() => openCard(c)}>
                <ServiceLogo contact={c} />
                <div className="grow">
                  <b>{c.label}</b>
                  <p>
                    {[
                      f.exposed && "Есть в базе утечек",
                      f.repeated && "Используется повторно",
                      f.weak && "Легко угадать",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
                <Icon name="ChevronRight" />
              </button>
            ) : null;
          })}
        </div>
      )}
    </div>
  );
}
