import { VaultAccess, lockVault } from "./vault-access";
import {privateIndex} from "./private-vault";
import { updatePassword, openField, sealField, type VaultKey } from "../../extension/vault-crypto.js";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileUp } from "lucide-react";
import { api, ApiError } from "./data";
import { parseChromeCsv, type ChromeCsvRow } from "./chrome-csv";
import "./chrome-import.css";

type Status =
  | "new"
  | "duplicate_existing"
  | "duplicate_file"
  | "invalid"
  | "created"
  | "quota"
  | "skipped";
type Line = {
  row: number;
  label: string;
  origin: string;
  username: string;
  status: Status;
  reason?: string;
};
type Batch = { items: Line[]; remaining: number };
type Action = "preview" | "commit";
type Props = { onImported: () => Promise<void>; onClose: () => void };
const statuses: Record<Status, string> = {
  new: "Новая карточка",
  duplicate_existing: "Уже в кабинете",
  duplicate_file: "Дубль в файле",
  invalid: "Ошибка",
  created: "Создана",
  quota: "Превышен лимит",
  skipped: "Пропущена",
};
const pageSize = 12;

function localPreview(input: ChromeCsvRow[]) {
  const first = new Map<string, number>();
  const credentials = new Map<number, ChromeCsvRow>();
  const lines: Line[] = input.map((item) => {
    const base = {
      row: item.row,
      label: item.name || item.origin,
      origin: item.origin,
      username: item.username,
    };
    if (item.issue) return { ...base, status: "invalid", reason: item.issue };
    const key = JSON.stringify([item.origin, item.username]);
    const prior = first.get(key);
    if (prior !== undefined)
      return {
        ...base,
        status: "duplicate_file",
        reason: "Повтор строки " + prior,
      };
    first.set(key, item.row);
    credentials.set(item.row, item);
    return { ...base, status: "new" };
  });
  return { lines, credentials };
}

function mergeLines(lines: Line[], changes: Line[]) {
  const byRow = new Map(changes.map((item) => [item.row, item]));
  return lines.map((item) => byRow.get(item.row) ?? item);
}

function checkBatch(result: Batch, sent: { row: number }[], allowed: Status[]) {
  const rows = new Set(sent.map((item) => item.row));
  if (
    !Number.isSafeInteger(result.remaining) ||
    result.remaining < 0 ||
    !Array.isArray(result.items) ||
    result.items.length !== rows.size ||
    !result.items.every(
      (item) => rows.delete(item.row) && allowed.includes(item.status),
    )
  ) {
    throw new Error("Сервер вернул неполный результат. Повторите проверку.");
  }
}

export function ChromeImport(props:Props) {
  return <VaultAccess>{vault=><ReadyImport {...props} vault={vault}/>}</VaultAccess>;
}
function ReadyImport({ onImported, onClose, vault }: Props & {vault:VaultKey}) {
  const snapshot=useRef("");
  const [phase, setPhase] = useState<"pick" | "inspect" | "review" | "done">(
    "pick",
  );
  const [fileName, setFileName] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [remaining, setRemaining] = useState<number | null>(null);
  const [selected, setSelected] = useState(new Set<number>());
  const [page, setPage] = useState(0);
  const [encrypting, setEncrypting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [auth, setAuth] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const [accountPassword, setAccountPassword] = useState("");
  const [factor, setFactor] = useState("");
  const epoch = useRef(0);
  const running = useRef(false);
  const originals = useRef(new Map<number, ChromeCsvRow>());
  const initialLines = useRef<Line[]>([]);
  const committed = useRef(new Map<number, Line>());
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(
    () => () => {
      epoch.current++;
      originals.current.clear();
      initialLines.current = [];
      committed.current.clear();
    },
    [],
  );

  async function preview(ticket: number) {
    const index = await privateIndex();
    const existing = new Set<string>();
    for (const item of index.items) {
      const username=item.login_box ? await openField(vault,item.id,"login",item.login_box)
        : item.uses_alias ? item.address : "";
      existing.add(JSON.stringify([item.origin,username]));
      if (!username && item.address) existing.add(JSON.stringify([item.origin,item.address]));
    }
    if(ticket!==epoch.current)return;
    snapshot.current=index.snapshot;
    const slots=index.remaining;
    const review:Line[]=initialLines.current.map(item=>item.status==="new" &&
      existing.has(JSON.stringify([item.origin,item.username])) ? {...item,status:"duplicate_existing"}:item);
    for (const item of review) {
      if (item.status !== "new") originals.current.delete(item.row);
    }
    initialLines.current = [];
    setLines(review);
    setRemaining(slots);
    setSelected(
      new Set(
        review
          .filter((item) => item.status === "new")
          .slice(0, slots ?? 0)
          .map((item) => item.row),
      ),
    );
    setPage(0);
    setPhase("review");
  }

  async function commit(ticket: number, key: VaultKey) {
    const pending = Array.from(selected).filter(
      (row) => !committed.current.has(row),
    );
    const rows = await Promise.all(pending.map(async row=>{
      const { name,origin,username,password }=originals.current.get(row)!;
      const id=crypto.randomUUID();
      const box=await updatePassword(key,id,0,null,password);
      const login_box=username ? await sealField(key,id,1,"login",username) : null;
      return {row,name,origin,box,login_box};
    }));
    if(ticket!==epoch.current)return;
    const result=await api<Batch>("/imports/chrome/private","POST",{rows,snapshot:snapshot.current});
    if(ticket!==epoch.current)return;
    checkBatch(result,rows,["created"]);
    for(const item of result.items) {
      committed.current.set(item.row,{...item,username:originals.current.get(item.row)!.username});
      originals.current.delete(item.row);
    }
    const slots=result.remaining;
    const report = mergeLines(lines, [...committed.current.values()]);
    setLines(
      report.map((item) =>
        item.status === "new" ? { ...item, status: "skipped" } : item,
      ),
    );
    originals.current.clear();
    committed.current.clear();
    setRemaining(slots);
    setSelected(new Set());
    setPage(0);
    setPhase("done");
    try {
      await onImported();
    } catch {
      if (ticket === epoch.current)
        setError(
          "Импорт завершён. Обновите список контактов, чтобы увидеть изменения.",
        );
    }
  }

  async function run(
    action: Action,
    ticket: number,
    proof?: { password: string; code: string | null },
    key?: VaultKey,
  ) {
    if (running.current || epoch.current !== ticket) return;
    running.current = true;
    setBusy(true);
    setError("");
    let confirmingAccount = Boolean(proof);
    try {
      if (proof) {
        await api("/auth/step-up", "POST", proof);
        if (epoch.current !== ticket) return;
        setAuth(null);
        confirmingAccount = false;
      }
      if (action === "preview") await preview(ticket);
      else if (key) await commit(ticket, key);
    } catch (reason) {
      if (epoch.current !== ticket) return;
      if (reason instanceof ApiError && reason.code === "STEP_UP_REQUIRED") {
        if (action === "commit") lockVault();
        else setAuth(action);
      } else {
        const message = (reason as Error).message;
        setError(
          reason instanceof ApiError && reason.code==="VERSION_CONFLICT" ?
            "Список изменился. Выберите файл заново, чтобы повторить проверку дублей." :
          action === "commit" &&
            !confirmingAccount &&
            (!(reason instanceof ApiError) ||
              reason.status === 0 ||
              reason.status >= 500)
            ? "Не удалось подтвердить результат импорта. Повторите импорт выбранных строк. Уже созданные карточки будут пропущены."
            : message,
        );
      }
    } finally {
      if (epoch.current === ticket) {
        running.current = false;
        setBusy(false);
      }
    }
  }

  async function read(file: File) {
    const ticket = ++epoch.current;
    running.current = false;
    originals.current.clear();
    committed.current.clear();
    initialLines.current = [];
    setLines([]);
    setSelected(new Set());
    setFileName(file.name);
    setError("");
    setAuth(null);
    setAccountPassword("");
    setFactor("");
    setBusy(true);
    setPhase("inspect");
    setEncrypting(false);
    try {
      if (file.size > 8 * 1024 * 1024)
        throw new Error("Размер файла превышает 8 МиБ.");
      const bytes = await file.arrayBuffer();
      if (epoch.current !== ticket) return;
      let text: string;
      try {
        text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      } catch {
        throw new Error("Выберите CSV-файл в кодировке UTF-8.");
      }
      const parsed = parseChromeCsv(text);
      if (parsed.length === 0)
        throw new Error(
          "В файле есть только заголовки. Выберите CSV со строками логинов.",
        );
      if (parsed.length > 3000)
        throw new Error(
          "За один раз можно перенести до 3000 записей. Разделите файл.",
        );
      const draft = localPreview(parsed);
      originals.current = draft.credentials;
      initialLines.current = draft.lines;
    } catch (reason) {
      if (epoch.current === ticket) {
        setBusy(false);
        setPhase("pick");
        setError((reason as Error).message);
      }
      return;
    }
    await run("preview", ticket);
  }

  function confirm(e: FormEvent) {
    e.preventDefault();
    if (!auth || running.current) return;
    const proof = { password: accountPassword, code: factor.trim() || null };
    setAccountPassword("");
    setFactor("");
    void run(auth, epoch.current, proof);
  }
  function toggle(row: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(row)) next.delete(row);
      else if (next.size < (remaining ?? 0)) next.add(row);
      return next;
    });
  }
  const ready = lines.filter((item) => item.status === "new");
  const duplicateCount = lines.filter((item) =>
    item.status.startsWith("duplicate_"),
  ).length;
  const invalidCount = lines.filter((item) => item.status === "invalid").length;
  const pages = Math.ceil(lines.length / pageSize);
  const review = phase === "review";
  const showList = (review || phase === "done") && !auth;
  return (
    <div className="chrome-import" aria-busy={busy}>
      <input
        ref={fileInput}
        className="chrome-import-file"
        tabIndex={-1}
        aria-label="CSV-файл Chrome"
        type="file"
        accept=".csv,text/csv"
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (file) void read(file);
        }}
      />
      {phase === "pick" && (
        <>
          <p>
            Выберите CSV, экспортированный из Менеджера паролей Google. Перед
            сохранением вы сможете проверить и выбрать карточки.
          </p>
          <button
            type="button"
            className="btn primary"
            onClick={() => fileInput.current?.click()}
          >
            <FileUp size={16} /> Выбрать CSV-файл
          </button>
          <small>
            До 8 МиБ и 3000 записей. Переносятся название, сайт, логин и пароль.
          </small>
        </>
      )}
      {phase !== "pick" && (
        <div className="chrome-import-source">
          <strong>{fileName}</strong>
          {!busy && !auth && (
            <button
              type="button"
              className="subtle-link"
              onClick={() => fileInput.current?.click()}
            >
              Выбрать другой файл
            </button>
          )}
        </div>
      )}
      {auth && (
        <form className="form" onSubmit={confirm}>
          <h3>Подтвердите доступ</h3>
          <label>
            Пароль от Твина
            <input
              type="password"
              autoComplete="current-password"
              required
              value={accountPassword}
              onChange={(e) => setAccountPassword(e.target.value)}
            />
          </label>
          <label>
            Код MFA, если включён
            <input
              autoComplete="one-time-code"
              value={factor}
              onChange={(e) => setFactor(e.target.value)}
            />
          </label>
          <button className="btn primary" disabled={busy}>
            Подтвердить
          </button>
        </form>
      )}
      {phase === "inspect" &&
        !auth &&
        (busy ? (
          <p role="status">Проверяем строки и ищем совпадения…</p>
        ) : (
          <button
            type="button"
            className="btn secondary"
            onClick={() => run("preview", epoch.current)}
          >
            Повторить проверку
          </button>
        ))}
      {showList && !(review && encrypting) && (
        <>
          <div>
            <h3>{review ? "Предпросмотр импорта" : "Результат импорта"}</h3>
            <p className="chrome-import-counts" role="status">
              {review ? "Новые" : "Создано карточек"} —{" "}
              {review
                ? ready.length
                : lines.filter((item) => item.status === "created").length}
              {" · "}Дубли — {duplicateCount}
              {" · "}Ошибки — {invalidCount}
              {!review && (
                <>
                  {" · "}Пропущено по выбору —{" "}
                  {lines.filter((item) => item.status === "skipped").length}
                  {lines.some((item) => item.status === "quota") && (
                    <>
                      {" · "}Сверх лимита —{" "}
                      {lines.filter((item) => item.status === "quota").length}
                    </>
                  )}
                </>
              )}
            </p>
          </div>
          {review && (
            <p className="chrome-import-note">
              Каждая новая карточка получит почтовый псевдоним и займёт одно
              место по тарифу. Совпадения по сайту и логину будут пропущены.
              {remaining !== null && <> Свободных мест — {remaining}.</>}
              {remaining !== null && ready.length > remaining && (
                <> Выберите до {remaining} новых карточек.</>
              )}
            </p>
          )}
          {review && ready.length > 0 && (
            <div className="chrome-import-actions">
              <button
                type="button"
                className="subtle-link"
                disabled={busy || !remaining}
                onClick={() =>
                  setSelected(
                    new Set(
                      ready.slice(0, remaining ?? 0).map((item) => item.row),
                    ),
                  )
                }
              >
                Выбрать доступные
              </button>
              <button
                type="button"
                className="subtle-link"
                disabled={busy || !selected.size}
                onClick={() => setSelected(new Set())}
              >
                Снять выбор
              </button>
            </div>
          )}
          <ul className="chrome-import-rows">
            {lines.slice(page * pageSize, (page + 1) * pageSize).map((item) => (
              <li key={item.row} className="chrome-import-row">
                {review && item.status === "new" && (
                  <input
                    type="checkbox"
                    aria-label={"Импортировать строку " + item.row}
                    checked={selected.has(item.row)}
                    disabled={
                      busy ||
                      (!selected.has(item.row) &&
                        selected.size >= (remaining ?? 0))
                    }
                    onChange={() => toggle(item.row)}
                  />
                )}
                <div>
                  <small>Строка {item.row}</small>
                  <strong>{item.label || "Без названия"}</strong>
                  {item.origin && <span>{item.origin}</span>}
                  <span>{item.username || "Без логина"}</span>
                  <small
                    className={
                      item.status === "invalid" ? "chrome-import-issue" : ""
                    }
                  >
                    {statuses[item.status]}
                    {item.reason ? " · " + item.reason : ""}
                  </small>
                </div>
              </li>
            ))}
          </ul>
          {pages > 1 && (
            <div className="chrome-import-actions">
              <button
                type="button"
                className="subtle-link"
                disabled={page === 0}
                onClick={() => setPage((n) => n - 1)}
              >
                Назад
              </button>
              <span>
                Страница {page + 1} из {pages}
              </span>
              <button
                type="button"
                className="subtle-link"
                disabled={page + 1 >= pages}
                onClick={() => setPage((n) => n + 1)}
              >
                Далее
              </button>
            </div>
          )}
        </>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {review && encrypting && (
        <>
            <button
              type="button"
              className="btn primary"
              disabled={busy || !selected.size}
              onClick={() => run("commit", epoch.current, undefined, vault)}
            >
              {busy
                ? "Сохраняем…"
                : "Зашифровать и импортировать (" + selected.size + ")"}
            </button>
        </>
      )}
      <div className="chrome-import-footer">
        {review && !auth && !encrypting && (
          <button
            type="button"
            className="btn primary"
            disabled={busy || !selected.size}
            onClick={() => setEncrypting(true)}
          >
            {busy ? "Сохраняем…" : "Импортировать (" + selected.size + ")"}
          </button>
        )}
        <button type="button" className="btn secondary" onClick={onClose}>
          {phase === "done" ? "Готово" : "Отмена"}
        </button>
      </div>
    </div>
  );
}
