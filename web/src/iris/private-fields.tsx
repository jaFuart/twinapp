import type { Extras } from "../private-vault";
import { LockKeyhole, Plus, Trash2 } from "lucide-react";

export function PrivateFields({
  data,
  change,
}: {
  data: Extras;
  change?: (v: Extras) => void;
}) {
  const { phone, last4, custom, note } = data;
  if (!change) {
    const rows = [
      { name: "Телефон", value: phone },
      { name: "Карта", value: last4 ? "•••• " + last4 : "" },
      ...custom,
      { name: "Заметка", value: note },
    ].filter((f) => f.value);
    return (
      <>
        {rows.map((r, i) => (
          <div className="vault-field" key={i}>
            <strong>{r.name}</strong>
            <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{r.value}</span>
          </div>
        ))}
      </>
    );
  }
  return (
    <section className="twin-extras">
      <strong>
        <LockKeyhole size={15} /> Личные поля
      </strong>
      <div className="twin-pair">
        <label>
          Телефон
          <input
            type="tel"
            value={phone}
            placeholder="+7"
            maxLength={30}
            onChange={(e) => change({ ...data, phone: e.target.value })}
          />
        </label>
        <label>
          Карта · 4 цифры
          <input
            inputMode="numeric"
            pattern="[0-9]{4}"
            maxLength={4}
            value={last4}
            placeholder="Последние 4"
            onChange={(e) => change({ ...data, last4: e.target.value })}
          />
        </label>
      </div>
      <label>
        Защищённая заметка
        <textarea
          rows={3}
          value={note}
          maxLength={3000}
          onChange={(e) => change({ ...data, note: e.target.value })}
        />
      </label>
      {custom.map(({ name, value }, i) => (
        <div key={i} className="twin-custom">
          <label>
            Название поля
            <input
              maxLength={50}
              required
              value={name}
              onChange={(e) =>
                change({
                  ...data,
                  custom: custom.map((f, j) => (i === j ? { ...f, name: e.target.value } : f)),
                })
              }
            />
          </label>
          <label>
            Значение
            <input
              maxLength={512}
              value={value}
              onChange={(e) =>
                change({
                  ...data,
                  custom: custom.map((f, j) =>
                    i === j ? { ...f, value: e.target.value } : f,
                  ),
                })
              }
            />
          </label>
          <button
            type="button"
            className="subtle-link"
            aria-label={"Убрать поле " + (i + 1)}
            onClick={() => change({ ...data, custom: custom.filter((_, j) => i !== j) })}
          >
            <Trash2 size={16} />
          </button>
        </div>
      ))}
      {custom.length < 12 && (
        <button
          className="subtle-link"
          type="button"
          onClick={() => change({ ...data, custom: [...custom, { name: "", value: "" }] })}
        >
          <Plus size={14} /> Добавить поле
        </button>
      )}
      <small>Поля шифруются на устройстве. Не вводите полный номер карты, PIN или CVV.</small>
    </section>
  );
}
