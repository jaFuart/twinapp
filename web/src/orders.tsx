import { useEffect, useState, type FormEvent } from "react";
import { api } from "./data";
import { Modal } from "./ui";

type Order = {
  id: string;
  invoice: number;
  status: string;
  amount_minor: number;
  created_at: number;
  refund_requested_at: number | null;
};
export function OrdersHistory({ periodEnd }: { periodEnd?: number | null }) {
  const [orders, setOrders] = useState<Order[]>([]),
    [error, setError] = useState(""),
    [target, setTarget] = useState<Order | null>(null),
    [password, setPassword] = useState(""),
    [code, setCode] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    const r = await api<{ items: Order[] }>("/me/orders");
    setOrders(r.items);
  }
  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, []);
  async function refund(e: FormEvent) {
    e.preventDefault();
    if (!target || busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/auth/step-up", "POST", { password, code: code || null });
      await api("/orders/" + target.id + "/refund-request", "POST");
      await load();
      setTarget(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPassword("");
      setCode("");
      setBusy(false);
    }
  }
  return (
    <section className="panel">
      <div className="section-title">
        <h2>Платёжные операции</h2>
        <button
          className="subtle-link"
          onClick={() => load().catch((e) => setError(e.message))}
        >
          Обновить
        </button>
      </div>
      {periodEnd && (
        <p>
          Период оплачен до {new Date(periodEnd * 1000).toLocaleString("ru-RU")}
          , продление вручную.
        </p>
      )}
      {orders.length ? (
        orders.map((o) => (
          <div key={o.id} className="admin-entry">
            <strong>Заказ №{o.invoice}</strong>
            <span>{o.amount_minor / 100} ₽</span>
            <span>
              {o.refund_requested_at
                ? "Запрос возврата принят"
                : o.status === "paid"
                  ? "Оплачен"
                  : o.status === "pending"
                    ? "Ожидает подтверждения"
                    : "Завершён с ошибкой"}
            </span>
            <small>
              {new Date(o.created_at * 1000).toLocaleDateString("ru-RU")}
            </small>
            {o.status === "paid" && !o.refund_requested_at && (
              <button
                className="subtle-link"
                onClick={() => {
                  setError("");
                  setTarget(o);
                }}
              >
                Запросить возврат
              </button>
            )}
          </div>
        ))
      ) : (
        <p>Заказов пока нет.</p>
      )}
      {error && !target && <p className="error">{error}</p>}
      {target && (
        <Modal
          title="Запрос возврата"
          onClose={() => {
            if (!busy) {
              setTarget(null);
              setPassword("");
              setCode("");
            }
          }}
        >
          <form className="form" onSubmit={refund}>
            <p>
              Запрос по заказу №{target.invoice} будет передан на рассмотрение.
              Статус оплаты изменится после обработки возврата.
            </p>
            <label>
              Подтвердите пароль
              <input
                required
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <label>
              Код MFA, если включён
              <input
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
            {error && <p className="error">{error}</p>}
            <button disabled={busy} className="btn primary">
              Отправить запрос
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
