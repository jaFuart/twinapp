import { useState, type FormEvent } from "react";
import { shortDate } from "../pult/demo";
import { api, type Renewal } from "../data";
import type { Actions } from "../detail";
import { Modal } from "../ui";
import { Icon, ServiceLogo } from "./parts";
import { localDay, humanDay, iso, money, monthly, nextDue, upcoming } from "./schedule";

const periods = {
  month: "Каждый месяц",
  week: "Каждую неделю",
  quarter: "Раз в квартал",
  year: "Ежегодно",
  once: "Один раз",
};
const path = "/me/reminders";
type Values = Omit<Renewal, "version" | "id">;
function Editor({ a, row, close }: { a: Actions; row: Renewal | null; close: () => void }) {
  const [requestId] = useState(() => crypto.randomUUID());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  async function send(info: Values | null) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if(a.demo){
        a.setDemo(s=>{
          const records=(s.reminders||[]).filter(r=>r.id!==row?.id);
          const next=info?[...records,{...info,id:row?.id||requestId,version:(row?.version||0)+1}]:records;
          return {...s,reminders:next};
        });
        a.notify(info?"Пример подписки сохранён":"Запись удалена из демо");
        close();
        return;
      }
      if (row)
        await api(path + "/" + row.id, info ? "PATCH" : "DELETE", {
          ...info,
          version: row.version,
        });
      else if (info) await api(path, "POST", info, { "Idempotency-Key": requestId });
      await a.reload();
      a.notify(info ? "Календарь обновлён" : "Запись удалена");
      close();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const get = (k: string) => String(data.get(k) || "").trim();
    const amount = get("amount").replace(",", ".");
    if (!/^\d{1,7}(\.\d{1,2})?$/.test(amount) || !Number(amount)) {
      setError("Укажите сумму в рублях с точностью до копейки.");
      return;
    }
    void send({
      name: get("name"),
      amount_minor: Math.round(Number(amount) * 100),
      interval: get("interval") as Renewal["interval"],
      first_date: get("date"),
      active: data.has("active"),
      identity_id: get("card") || null,
      notice_days: Number(get("notice")),
      card_name: get("card_name"),
      last4: get("last4"),
    });
  }
  return (
    <Modal title={row ? "Изменить подписку" : "Новая подписка"} onClose={close}>
      <form className="form" onSubmit={submit}>
        <label>
          Сервис
          <input
            name="name"
            required
            maxLength={80}
            defaultValue={row?.name}
            placeholder="Кинопоиск"
            autoFocus
          />
        </label>
        <label>
          Маска
          <select name="card" defaultValue={row?.identity_id || ""}>
            <option value="">Без привязки</option>
            {a.space.identities.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label} · {c.email_alias.address}
              </option>
            ))}
          </select>
        </label>
        <div className="twin-pair">
          <label>
            Сумма, ₽
            <input
              name="amount"
              inputMode="decimal"
              maxLength={10}
              required
              defaultValue={row ? row.amount_minor / 100 : ""}
              placeholder="299"
            />
          </label>
          <label>
            Период
            <select name="interval" defaultValue={row?.interval || "month"}>
              {Object.entries(periods).map(([v, t]) => (
                <option value={v} key={v}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <label>
            Первый платёж
            <input
              name="date"
              type="date"
              required
              min="2000-01-01"
              max="2199-12-31"
              defaultValue={row?.first_date || iso(localDay())}
            />
          </label>
          <label>
            Напомнить за, дней
            <input
              name="notice"
              type="number"
              step={1}
              required
              min={0}
              max={30}
              defaultValue={row?.notice_days ?? 3}
            />
          </label>
        </div>
        <div className="twin-pair">
          <label>
            Название карты
            <input
              name="card_name"
              autoComplete="off"
              maxLength={40}
              placeholder="Для покупок"
              defaultValue={row?.card_name || ""}
            />
          </label>
          <label>
            Последние 4 цифры
            <input
              name="last4"
              autoComplete="off"
              maxLength={4}
              pattern="[0-9]{4}"
              inputMode="numeric"
              placeholder="0000"
              defaultValue={row?.last4 || ""}
            />
          </label>
        </div>
        <p className="subtle">Карта по желанию. Не вводите полный номер и код с оборота.</p>
        <label className="twin-check">
          <input name="active" type="checkbox" defaultChecked={row?.active ?? true} />
          Учитывать в календаре
        </label>
        <p className="subtle">
          Напоминание появится в кабинете и во входящих. Чтобы прекратить списания, отмените
          подписку у продавца.
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="row wrap">
          <button type="submit" className="app-btn dark" disabled={busy}>
            Сохранить
          </button>
          {row && (
            <button
              type="button"
              className="app-btn"
              disabled={busy}
              onClick={() => (confirm ? send(null) : setConfirm(true))}
            >
              {confirm ? "Подтвердить удаление" : "Удалить запись"}
            </button>
          )}
        </div>
      </form>
    </Modal>
  );
}
export function RenewalNotice({ rows }: { rows: Renewal[] }) {
  const notices = upcoming(rows);
  if (!notices.length) return null;
  const { r, due } = notices[0];
  return (
    <a className="box between twin-notice" href="#app/pay">
      <div className="grow">
        <strong>
          {due === localDay() ? "Сегодня" : humanDay(due)} · {r.name}
        </strong>
        <p>
          {money(r.amount_minor)}
          {notices.length > 1 ? " · ещё " + (notices.length - 1) : ""}
        </p>
      </div>
      <Icon name="ChevronRight" />
    </a>
  );
}
export function Renewals({ actions: a }: { actions: Actions }) {
  const rows = a.space.reminders || [];
  const [offset, setOffset] = useState(0);
  const [edit, setEdit] = useState<Renewal | null | undefined>();
  const today = localDay();
  const { from, charges, total } = monthly(rows, today, offset);
  const month = new Date(from * 86400000).toLocaleDateString("ru-RU", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
  return (
    <div className="inside">
      <div className="between wrap">
        <h1>Подписки и расходы</h1>
        <button className="app-btn dark" onClick={() => setEdit(null)}>
          <Icon name="Plus" size={16} />
          Добавить подписку
        </button>
      </div>
      <p className="lead">
        {a.demo ? "Демо. Изменения видны только в этой вкладке." : "Запланированные расходы по вашим записям."} Твин не проводит платежи.
      </p>
      <div className="dashboard-grid">
        <article className="box twin-calendar">
          <div className="between">
            <button
              aria-label="Предыдущий месяц"
              disabled={offset <= -120}
              onClick={() => setOffset(offset - 1)}
              className="app-small round"
            >
              <Icon name="ChevronLeft" />
            </button>
            <button onClick={() => setOffset(0)} title="К текущему месяцу">
              {month}
            </button>
            <button
              aria-label="Следующий месяц"
              disabled={offset >= 120}
              onClick={() => setOffset(offset + 1)}
              className="app-small round"
            >
              <Icon name="ChevronRight" />
            </button>
          </div>
          <strong>{money(total)}</strong>
          <small>Платежей по плану · {charges.length}</small>
          <div className="twin-bars" aria-hidden="true">
            {Array.from({ length: 31 }, (_, i) => {
              const sum = charges
                .filter((c) => c.due === from + i)
                .reduce((s, c) => s + c.r.amount_minor, 0);
              return (
                <span
                  key={i}
                  style={{
                    height: (sum ? 12 + (88 * sum) / total : 5) + "%",
                    opacity: sum ? 1 : 0.24,
                  }}
                />
              );
            })}
          </div>
        </article>
        <article className="box">
          <h2>Календарь</h2>
          {charges.length ? (
            charges.map(({ due, r }) => (
              <button key={r.id + due} className="dash-row" onClick={() => setEdit(r)}>
                <ServiceLogo name={r.name} />
                <div className="grow">
                  <b>{r.name}</b>
                  <p>
                    {humanDay(due)}
                    {due === today ? " · сегодня" : ""}
                  </p>
                </div>
                <b>{money(r.amount_minor)}</b>
              </button>
            ))
          ) : (
            <p className="lead">На этот месяц пока ничего не запланировано.</p>
          )}
        </article>
      </div>
      <article className="box">
        <h2>Все подписки</h2>
        {!rows.length && (
          <p className="lead">
            Добавьте первую подписку, чтобы получить напоминание перед списанием.
          </p>
        )}
        {rows.map((r) => {
          const next = nextDue(r);
          const card = a.space.identities.find((c) => c.id === r.identity_id);
          return (
            <button key={r.id} className="dash-row" onClick={() => setEdit(r)}>
              <ServiceLogo contact={card} name={r.name} />
              <div className="grow">
                <b>{r.name}</b>
                <p>
                  {!r.active
                    ? "Скрыта из календаря"
                    : next === undefined
                      ? "Завершена"
                      : periods[r.interval] + " · " + humanDay(next)}
                  {r.card_name && " · " + r.card_name}
                  {r.last4 && " · •• " + r.last4}
                  {card && card.label!==r.name && " · " + card.label}
                  {next!==undefined && " · Напомнить "+shortDate(next-r.notice_days)}
                </p>
              </div>
              <b>{money(r.amount_minor)}</b>
              <Icon name="ChevronRight" size={17} />
            </button>
          );
        })}
      </article>
      {edit !== undefined && <Editor a={a} row={edit} close={() => setEdit(undefined)} />}
    </div>
  );
}
