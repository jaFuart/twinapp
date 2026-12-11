import { useEffect, useRef, type ReactNode } from "react";
import {
  AtSign,
  ShoppingBag,
  Tags,
  Clapperboard,
  Copy,
  Mail,
  ChevronRight,
  Search,
  X,
  Check,
  Sparkles,
  Layers3,
  ArrowUpRight,
  Pause,
  ShieldCheck,
  Inbox,
} from "lucide-react";
import { service, dateLabel, type Identity, type Message } from "./data";

export function Logo() {
  return (
    <span className="brand">
      <svg width="37" height="37" viewBox="0 0 42 42" aria-hidden="true">
        <g
          fill="none"
          stroke="currentColor"
          strokeWidth="3.3"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M3 19 21 7l18 12" />
          <path d="m3 26 18-12 18 12" />
          <path d="m8 30 13-9 13 9" />
          <path d="m14 34 7-5 7 5" />
        </g>
      </svg>
      <strong>Укрытие</strong>
    </span>
  );
}
export function Spot({
  contact,
  small = false,
}: {
  contact?: Identity;
  small?: boolean;
}) {
  const type = service(contact).kind;
  const Icon = {
    shop: ShoppingBag,
    board: Tags,
    media: Clapperboard,
    other: AtSign,
  }[type as "shop"];
  return (
    <span className={"spot " + type + (small ? " small" : "")}>
      <Icon size={small ? 19 : 22} strokeWidth={1.7} />
    </span>
  );
}
export function ServiceMark({ contact }: { contact?: Identity }) {
  const s = service(contact);
  if (contact?.site_host === "ozon.ru")
    return (
      <span className="sender-mark oz" aria-hidden="true">
        O<span>З</span>
      </span>
    );
  if (contact?.site_host === "avito.ru")
    return (
      <span className="sender-mark av" aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
      </span>
    );
  if (contact?.site_host === "kinopoisk.ru")
    return (
      <span className="sender-mark kp" aria-hidden="true">
        К
      </span>
    );
  return <span className="sender-mark generic">{s.name.slice(0, 1)}</span>;
}
export function Status({ state }: { state: string }) {
  return (
    <span className={"status " + (state === "active" ? "on" : "off")}>
      {state === "active" ? <span /> : <Pause size={10} />}{" "}
      {state === "active"
        ? "Активен"
        : state === "disabled"
          ? "Отключён"
          : state === "deleted"
            ? "Удалён"
            : "Приостановлен"}
    </span>
  );
}
export function ContactCard({
  contact: c,
  onOpen,
  onCopy,
}: {
  contact: Identity;
  onOpen: () => void;
  onCopy: () => void;
}) {
  return (
    <article className={"contact-card " + service(c).kind}>
      <button
        className="card-open"
        onClick={onOpen}
        aria-label={"Открыть контакт " + c.label}
      >
        <span className="card-top">
          <Spot contact={c} />
          <Status state={c.email_alias.state} />
        </span>
        <strong>{c.label}</strong>
        <span className="host">{c.site_host || "Почтовый контакт"}</span>
      </button>
      <div className="alias-strip">
        <AtSign size={15} />
        <span title={c.email_alias.address}>{c.email_alias.address}</span>
        <button
          aria-label={"Скопировать адрес " + c.label}
          title="Скопировать адрес"
          onClick={onCopy}
        >
          <Copy size={15} />
        </button>
      </div>
    </article>
  );
}
export function MessageList({
  messages,
  contacts,
  open,
}: {
  messages: Message[];
  contacts: Identity[];
  open: (m: Message) => void;
}) {
  return (
    <div className="message-list">
      {messages.map((m) => {
        const c = contacts.find((v) => v.id === m.identity_id);
        return (
          <button
            key={m.id}
            className={"message-row " + (m.read ? "" : "unread")}
            onClick={() => open(m)}
          >
            <span
              className={"read-dot " + (m.read ? "read" : "")}
              aria-label={m.read ? "Прочитано" : "Не прочитано"}
            />
            <ServiceMark contact={c} />
            <span className="mail-content">
              <strong>
                {m.direction === "outbound"
                  ? "Ваш ответ"
                  : m.id.startsWith("m") && c?.id.startsWith("c")
                    ? service(c).name
                    : m.sender}
              </strong>
              <span>{m.subject || "Без темы"}</span>
            </span>
            <span className={"mail-tag " + service(c).kind}>
              {c?.label || "Контакт"}
            </span>
            <time>{dateLabel(m.created_at)}</time>
            <ChevronRight size={16} className="row-chevron" />
          </button>
        );
      })}
    </div>
  );
}
export function SectionTitle({
  title,
  count,
  action,
  onAction,
}: {
  title: string;
  count?: number;
  action?: string;
  onAction?: () => void;
}) {
  return (
    <div className="section-title">
      <h2>
        {title}
        {count !== undefined && <span className="count">{count}</span>}
      </h2>
      {action && (
        <button className="text-button" onClick={onAction}>
          {action}
          <ChevronRight size={16} />
        </button>
      )}
    </div>
  );
}
export function Empty({
  title,
  body,
  type = "mail",
  action,
}: {
  title: string;
  body?: string;
  type?: "mail" | "contacts" | "search";
  action?: ReactNode;
}) {
  const Icon =
    type === "contacts" ? Layers3 : type === "search" ? Search : Inbox;
  return (
    <div className="empty">
      <span>
        <Icon size={27} />
      </span>
      <h3>{title}</h3>
      {body && <p>{body}</p>}
      {action}
    </div>
  );
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = box.current;
    if (!d) return;
    const previous = document.activeElement as HTMLElement;
    d.showModal();
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      d.close();
      document.body.style.overflow = prev;
      previous?.focus();
    };
  }, []);
  return (
    <dialog
      ref={box}
      className={"modal " + (wide ? "wide" : "")}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === box.current) {
          const r = box.current.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            onClose();
        }
      }}
      aria-labelledby="modal-heading"
    >
      <div className="modal-head">
        <h2 id="modal-heading">{title}</h2>
        <button className="icon-btn" onClick={onClose} aria-label="Закрыть">
          <X size={20} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function Toggle({
  label,
  description,
  on,
  disabled,
  onChange,
}: {
  label: string;
  description: string;
  on: boolean;
  disabled?: boolean;
  onChange: () => void;
}) {
  return (
    <label className="toggle-row">
      <span>
        <strong>{label}</strong>
        <small>{description}</small>
      </span>
      <input
        type="checkbox"
        className="switch"
        checked={on}
        disabled={disabled}
        onChange={onChange}
      />
    </label>
  );
}
export function Guide() {
  return (
    <div className="guide">
      {[
        {
          icon: Layers3,
          t: "Создайте отдельный контакт",
          s: "Дайте ему понятное имя, например «Покупки». У контакта появится собственный почтовый адрес.",
        },
        {
          icon: Mail,
          t: "Используйте адрес при регистрации",
          s: "Расширение подставит адрес в форму. Откройте входящее письмо в кабинете и скопируйте код подтверждения.",
        },
        {
          icon: ShieldCheck,
          t: "Сохраните данные для входа",
          s: "В карточке сайта можно создать логин и пароль, добавить одноразовые коды и поделиться выбранными контактными данными.",
        },
      ].map(({ icon: I, t, s }) => (
        <div key={t}>
          <span>
            <I size={20} />
          </span>
          <section>
            <h3>{t}</h3>
            <p>{s}</p>
          </section>
        </div>
      ))}
      <p className="notice">
        Деморежим использует примеры писем и адреса .test. Внешняя доставка и
        телефонные номера требуют подключения поставщиков.
      </p>
    </div>
  );
}
export { Check, Sparkles, ArrowUpRight };
