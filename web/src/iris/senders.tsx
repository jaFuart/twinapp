import { useEffect, useState } from "react";
import { Download, VolumeX } from "lucide-react";
import { api, normalizeMessage, type Message } from "../data";
import type { Actions } from "../detail";

type Rule = { id: string; sender: string; silent: boolean };
export function Senders({ id }: { id: string }) {
  const path = "/identities/" + id + "/senders";
  const [rows, setRows] = useState<Rule[]>([]);
  const [sender, setSender] = useState("");
  const [silent, setSilent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let current = true;
    api<{ items: Rule[] }>(path)
      .then((r) => {
        if (current) setRows(r.items);
      })
      .catch((e) => {
        if (current) setError(e.message);
      });
    return () => {
      current = false;
    };
  }, [path]);
  async function save(remove?: Rule) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (remove) {
        await api(path + "/" + remove.id, "DELETE");
        setRows(rows.filter((r) => r.id !== remove.id));
      } else {
        const rule = await api<Rule>(path, "POST", { sender, silent });
        setRows([rule, ...rows.filter((r) => r.id !== rule.id)]);
        setSender("");
        setSilent(false);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="twin-rules">
      <summary>Разрешённые отправители · {rows.length}</summary>
      <p className="subtle">
        Правило действует только для этой маски. Оно сверяет адрес в письме и не подтверждает
        личность отправителя. Проверка вложений сохраняется.
      </p>
      <div className="form">
        <label>
          Адрес отправителя
          <input
            type="email"
            placeholder="shop@example.com"
            value={sender}
            maxLength={254}
            onChange={(e) => setSender(e.target.value)}
          />
        </label>
        <label className="twin-check">
          <input
            type="checkbox"
            checked={silent}
            onChange={(e) => setSilent(e.target.checked)}
          />
          Без уведомлений и пересылки
        </label>
        <button
          type="button"
          className="app-btn"
          disabled={!sender || busy}
          onClick={() => save()}
        >
          Сохранить правило
        </button>
      </div>
      {rows.map((r) => (
        <div key={r.id} className="between wrap">
          <button
            title="Изменить правило"
            onClick={() => {
              setSender(r.sender);
              setSilent(r.silent);
            }}
          >
            {r.silent && <VolumeX size={15} />} {r.sender}
          </button>
          <button className="subtle-link" disabled={busy} onClick={() => save(r)}>
            Убрать
          </button>
        </div>
      ))}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </details>
  );
}
export function FileLinks({ message: m }: { message: Message }) {
  if (!m.attachments?.length || m.state !== "inbox") return null;
  return (
    <div className="twin-attachments">
      <strong>Вложения · {m.attachments.length}</strong>
      {m.attachments.map((f) => (
        <a key={f.id} href={"/api/v1/messages/" + m.id + "/files/" + f.id} download={f.name}>
          <Download size={18} />
          <span className="grow">{f.name}</span>
          <small>{Math.ceil(f.size / 1024)} КБ</small>
        </a>
      ))}
      <small>Открывайте файлы только от знакомых отправителей.</small>
    </div>
  );
}
export function SenderDecision({ a, message: m }: { a: Actions; message: Message }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function decide(action: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api<Message>("/messages/" + m.id + "/decision", "POST", {
        action,
      });
      a.replaceMessage(normalizeMessage(updated));
      await a.reload();
      a.notify(action === "block" ? "Отправитель заблокирован" : "Письмо во входящих");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="twin-decide">
      <strong>Новый отправитель</strong>
      <p>Проверьте адрес. До вашего решения вложения и ответы недоступны.</p>
      <div className="row wrap">
        {Object.entries({
          once: "Принять один раз",
          allow: "Разрешить",
          silent: "Принимать тихо",
          block: "Блокировать",
        }).map(([v, t]) => (
          <button
            key={v}
            className={"app-btn" + (v === "allow" ? " dark" : "")}
            disabled={busy}
            onClick={() => decide(v)}
          >
            {t}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </div>
  );
}
