import { useEffect, useRef, useState } from "react";
import { Letter, type Actions } from "../detail";
import { type Message, type Identity, dateLabel } from "../data";
import { stream, fits } from "./activity";
import { Modal } from "../ui";
import { pages, type Page } from "./navigation";
import { Icon, ServiceLogo, Tool } from "./parts";

export type MailSelection = { id?: string; contact?: string; reply?: boolean };
type MailProps = {
  actions: Actions;
  page: Page;
  query: string;
  reset: () => void;
  openCard: (c: Identity) => void;
  select: (m?: Message, reply?: boolean) => void;
  selection: MailSelection;
  more: () => void;
  moreBusy: boolean;
  compose: () => void;
};
const labels: Record<string, string> = {
  all: "Все",
  unread: "Непрочитанные",
  codes: "Коды",
  request: "Запросы",
  events: "События",
  sms: "SMS",
  call: "Звонки",
  outbound: "Исходящие",
  quarantine: "Карантин",
};
export function Mailbox({
  actions: a,
  page,
  query,
  reset,
  openCard,
  select,
  selection,
  more,
  moreBusy,
  compose,
}: MailProps) {
  const { space } = a;
  const channel=page==="sms"?"sms":page==="calls"?"call":"";
  const feed=stream(space,page!=="mail",a.demo);
  const [tab, filter] = useState(channel || (location.hash==="#app/inbox/request" ? "request" : "all")),
    [contact, choose] = useState(selection.contact || "all"),
    [period, limit] = useState("all"),
    [filters, options] = useState(!!selection.contact);
  const [loading, setLoading] = useState(false);
  const current = feed.find((m) => m.id === selection.id);
  const pane = useRef<HTMLElement>(null);
  const q = query.toLowerCase().trim();
  const outgoing = tab === "outbound";
  const items = feed.filter((m) => {
    const c = space.identities.find((x) => x.id === m.identity_id);
    return (
      fits(m, tab, selection.id) &&
      (contact === "all" || contact === m.identity_id) &&
      (period === "all" || Date.now() / 1000 - m.created_at < Number(period) * 86400) &&
      (!q ||
        [m.subject, m.sender, c?.label, c?.email_alias.address, m.body_text].some((s) =>
          s?.toLowerCase().includes(q),
        ))
    );
  });
  useEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
  }, [selection.id]);
  useEffect(() => {
    if (selection.contact) {
      choose(selection.contact);
      options(true);
      filter("all");
      limit("all");
    }
  }, [selection.contact]);
  useEffect(() => {
    if (current?.state === "request" || current?.state === "quarantine") filter(current.state);
    else if (current?.channel) filter(t => fits(current,t,current.id)?t:current.channel==="call"?"call":current.channel==="sms"?"sms":"events");
    else if (current?.direction === "outbound") filter("outbound");
    else if (current) filter((t) => (fits(current,t,current.id) ? t : "all"));
  }, [current?.id,current?.state]);
  const filtered = q || tab !== (channel||"all") || contact !== "all" || period !== "all";
  async function reload() {
    if (loading) return;
    setLoading(true);
    try {
      await a.reload();
      a.notify("Входящие обновлены");
    } catch (e) {
      a.notify((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className={"mail-frame " + (current ? "focused" : "")}>
      <section className="mail-pane">
        <div className="mail-actions">
          <div className="between">
            <h1>{outgoing ? "Исходящие" : pages[page]}</h1>
            <div className="row mail-tools">
              <Tool
                name="ListFilter"
                label="Фильтры писем"
                onClick={() => options(!filters)}
                aria-expanded={filters}
                className="round app-small"
                size={16}
              />
              {!a.demo && (
                <Tool
                  name="RefreshCw"
                  label="Обновить"
                  disabled={loading}
                  onClick={reload}
                  className="round app-small"
                  size={16}
                />
              )}
              <Tool
                name="SquarePen"
                label="Написать"
                onClick={compose}
                className="round app-small"
              />
            </div>
          </div>
          {!channel && <div className="in-tabs twin-tabs">
            {Object.entries(labels)
              .filter(([v]) => !((v==="quarantine" || v==="request") && a.demo) && (!["sms","call","events"].includes(v) || (page==="inbox" && !a.demo)))
              .map(([v, t]) => (
                <button
                  key={v}
                  aria-pressed={tab === v}
                  onClick={() => {
                    filter(v);
                    select();
                  }}
                >
                  {t}{v==="request" && space.messages.some(x=>x.state==="request") && " · "+space.messages.filter(x=>x.state==="request").length}
                </button>
              ))}
          </div>}
          {filters && (
            <div className="mail-criteria">
              <select
                aria-label="Фильтр по контакту"
                value={contact}
                onChange={(e) => {
                  choose(e.target.value);
                  select();
                }}
              >
                <option value="all">Все маски</option>
                {space.identities.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
              <select
                aria-label="Период писем"
                value={period}
                onChange={(e) => {
                  limit(e.target.value);
                  select();
                }}
              >
                <option value="all">За всё время</option>
                <option value="1">За сутки</option>
                <option value="7">За неделю</option>
              </select>
            </div>
          )}
        </div>
        <div id="rows">
          {space.forwarding.inbound_paused && (
            <div className="mail-status" role="status">
              <Icon name="MailWarning" size={16} />
              Приём почты приостановлен.
            </div>
          )}
          {["call","sms"].includes(tab) && <div className="mail-status" role="status">
            <Icon name="Phone" size={16}/>
            {space.phoneLab?"Учебная линия. Откройте телефон в карточке.":"Оператор пока не подключён. Реальные SMS и звонки появятся после подключения номера."}
          </div>}
          {items.length ? (
            items.map((m) => {
              const c = space.identities.find((c) => c.id === m.identity_id);
              return (
                <button
                  key={m.id}
                  onClick={() => select(m)}
                  className={
                    "message-row " +
                    (selection.id === m.id ? "selected " : "") +
                    (m.read ? "" : "unread")
                  }
                >
                  <ServiceLogo contact={c} />
                  <div className="grow">
                    <div className="between">
                      <b className="ell">{m.lab?"Учебная линия · "+c?.label:outgoing ? "Ваш ответ" : c?.label || m.sender}</b>
                      <time>{dateLabel(m.created_at)}</time>
                    </div>
                    <strong className="ell">
                      <Icon
                        name={m.channel==="call"?"Phone":m.channel==="sms"?"MessageSquare":m.channel==="event"?"MailPlus":m.channel==="reminder"?"CreditCard":["quarantine","request"].includes(m.state)?"MailWarning":"Mail"}
                        size={13}
                      />{" "}
                      {m.subject || "Без темы"}{m.attachments?.length ? " · "+m.attachments.length+" влож." : ""}
                    </strong>
                    <small className="ell">
                      {["quarantine","request"].includes(m.state)
                        ? (m.state==="request"?"Запрос · ":"Карантин · ") + m.sender
                        : m.body_text || m.sender}
                    </small>
                  </div>
                </button>
              );
            })
          ) : (
            <div className="nothing">
              <Icon name="Inbox" size={28} />
              <b>Здесь пока пусто</b>
              <p>
                {filtered ? "Проверьте фильтр и запрос." : "Новые сообщения появятся здесь."}
              </p>
              {filtered ? (
                <button
                  className="app-btn"
                  onClick={() => {
                    choose("all");
                    limit("all");
                    filter(channel||"all");
                    select();
                    reset();
                  }}
                >
                  Сбросить
                </button>
              ) : (
                <a href={a.demo ? "#demo/cards" : "#app/cards"} className="app-btn">
                  К маскам
                </a>
              )}
            </div>
          )}
          {space.nextCursor && !["events","call","sms"].includes(tab) && (
            <button className="app-btn load-more" disabled={moreBusy} onClick={more}>
              {moreBusy ? "Загружаем…" : "Загрузить ещё письма"}
            </button>
          )}
        </div>
      </section>
      <section className="message-pane" ref={pane}>
        {current ? (
          <>
            <div className="read-head between">
              <button className="row" onClick={() => select()}>
                <Icon name="ChevronLeft" />
                Назад
              </button>
              <div className="row">
                {space.identities
                  .filter((c) => c.id === current.identity_id)
                  .map((c) => (
                    <Tool
                      key={c.id}
                      name="ContactRound"
                      label="Показать маску"
                      onClick={() => openCard(c)}
                      className="app-small round"
                    />
                  ))}
              </div>
            </div>
            {current.channel ? <div className="read-body letter">
              <h2>{current.subject}</h2><p>{current.lab?"Учебная линия · ":""}{current.sender} · {dateLabel(current.created_at)}</p>
              <div className="letter-body">{current.body_text}</div>
              {current.channel==="reminder" ? <a className="app-btn" href="#app/pay">Открыть календарь</a> :
                space.identities.filter(c=>c.id===current.identity_id).map(c=><button key={c.id} className="app-btn" onClick={()=>openCard(c)}>Открыть маску</button>)}
            </div> : <Letter
              {...a}
              key={current.id + String(!!selection.reply)}
              message={current}
              openCard={openCard}
              startReply={selection.reply && canReply(current, space)}
            />}
          </>
        ) : (
          <div className="empty">
            <span>
              <Icon name="MailOpen" size={62} />
            </span>
            <h2>Выберите сообщение</h2>
            <p>Здесь появится текст сообщения.</p>
          </div>
        )}
      </section>
    </div>
  );
}
function canReply(m: Message, space: Actions["space"]) {
  return (
    m.direction === "inbound" &&
    !space.forwarding.outbound_paused &&
    !["request","quarantine"].includes(m.state) &&
    m.safe_reply !== false &&
    space.identities.some((c) => c.id === m.identity_id && c.email_alias.state === "active")
  );
}
export function Compose({
  actions,
  select,
}: {
  actions: Actions;
  select: (m?: Message, reply?: boolean) => void;
}) {
  const { space, close } = actions;
  const threads = new Set<string>();
  const items = space.messages.filter((m) => {
    if (!canReply(m, space) || threads.has(m.conversation_id)) return false;
    threads.add(m.conversation_id);
    return true;
  });
  const [current, choose] = useState(items[0]?.id || "");
  const item = items.find((m) => m.id === current);
  return (
    <Modal title="Написать" onClose={close}>
      {item ? (
        <div className="form">
          <p>С адреса маски можно ответить в существующей переписке.</p>
          <label>
            Письмо
            <select value={current} onChange={(e) => choose(e.target.value)}>
              {items.map((m) => (
                <option value={m.id} key={m.id}>
                  {m.sender} · {m.subject || "Без темы"}
                </option>
              ))}
            </select>
          </label>
          <p className="notice">
            От кого ·{" "}
            {space.identities.find((c) => c.id === item.identity_id)?.email_alias.address}
            <br />
            Кому · {item.sender}
          </p>
          <button className="app-btn dark" onClick={() => select(item, true)}>
            Написать ответ
          </button>
        </div>
      ) : (
        <div className="form">
          <p>
            {space.forwarding.outbound_paused
              ? "Отправка ответов временно отключена. Входящие и сохранённые письма можно открыть в кабинете."
              : "Твин позволяет отвечать только в существующей переписке. Откройте входящее письмо на активной маске, чтобы начать ответ."}
          </p>
          <a
            className="app-btn dark"
            href={actions.demo ? "#demo/inbox" : "#app/inbox"}
            onClick={close}
          >
            К письмам
          </a>
        </div>
      )}
    </Modal>
  );
}
