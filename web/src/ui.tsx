import { useLayoutEffect, useRef, useId, type ReactNode } from "react";
import { Mail, Check, Sparkles, Layers3, ArrowUpRight, Pause, ShieldCheck } from "lucide-react";
import { Tool } from "./iris/parts";
export { Logo } from "./iris/parts";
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

export function Modal({
  title,
  children,
  onClose,
  wide = false,
  className = "",
  custom = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  className?: string;
  custom?: boolean;
}) {
  const heading = useId();
  const box = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const d = box.current;
    if (!d) return;
    const previous = document.activeElement as HTMLElement;
    d.showModal();
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      d.close();
      document.body.style.overflow = prev;
      previous?.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={box}
      className={"modal " + (wide ? "wide " : "") + className}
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
      aria-label={custom ? title : undefined}
      aria-labelledby={custom ? undefined : heading}
    >
      {!custom && (
        <div className="dlg-head">
          <h2 id={heading}>{title}</h2>
          <Tool
            name="X"
            label="Закрыть"
            className="round modal-x"
            onClick={onClose}
            size={21}
          />
        </div>
      )}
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
        Деморежим использует примеры писем и тестовые адреса. Внешняя доставка и телефонные
        номера требуют подключения поставщиков.
      </p>
    </div>
  );
}
export { Check, Sparkles, ArrowUpRight };
