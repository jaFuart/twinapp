import { useState } from "react";
import { Protection } from "./security";
import { RenewalNotice } from "./renewals";
import { type Message, type Identity, type Space, dateLabel } from "../data";
import { verificationCode } from "../mail-code";
import { Gauge, Icon, Plastic, ServiceLogo, Trend, type SymbolName } from "./parts";
import { pages, type Page } from "./navigation";
import { CodeButton } from "./code";
import type { Organizer } from "./cards";

function Activity({ values }: { values: number[][] }) {
  const max = Math.max(1, ...values.flat());
  return (
    <svg
      viewBox="0 0 240 110"
      width="100%"
      aria-label="Активность за последние 30 дней"
      role="img"
    >
      <g fill="none" strokeWidth="2.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 98H236 M4 63H236 M4 28H236" stroke="#aaa" opacity=".22" />
        {values.map((points, i) => (
          <polyline
            key={i}
            points={points
              .map((y, x) =>
                [5 + (x * 230) / (points.length - 1), 98 - (y * 86) / max].join(","),
              )
              .join(" ")}
            stroke={["#238d81", "var(--accent)", "#a597e4"][i]}
          />
        ))}
      </g>
    </svg>
  );
}
type Props = {
  assessment: boolean;
  organizer: Organizer;
  space: Space;
  demo: boolean;
  openCard: (c: Identity) => void;
  openLetter: (m: Message) => void;
  create: () => void;
};
export function Overview({
  assessment,
  organizer,
  space,
  demo,
  openCard,
  openLetter,
  create,
}: Props) {
  const prefix = demo ? "#demo/" : "#app/";
  const incoming = space.messages.filter((m) => m.direction === "inbound" && !["request", "quarantine"].includes(m.state));
  const stamps = Array.from({ length: 30 }, (_, i) => Date.now() / 1000 - (29 - i) * 86400);
  const received = incoming.filter((m) => m.created_at > stamps[0] - 86400);
  const recent = space.identities
    .filter((c) => organizer.get(c).folder === "active")
    .slice(0, 3);
  const created = space.identities.filter((c) => c.created_at > stamps[0] - 86400);
  const unread = received.filter((m) => !m.read);
  const codes = received.filter(
    (m) => !m.state.includes("quarant") && verificationCode(m.subject || "", m.body_text || ""),
  );
  const values = [created, unread, codes].map((items) =>
    stamps.map((t) => items.filter((x) => x.created_at <= t).length),
  );
  const mfa = space.mfa;
  const showChecks = assessment && !demo;
  const enabled = Number(!!mfa) + Number(!!space.privateVault);
  const active = space.identities.filter((c) => c.email_alias.state === "active");
  return (
    <div className="inside">
      <h1>{assessment ? "Уровень защиты" : demo ? "Привет, Мила!" : "Добро пожаловать!"}</h1>
      <p className="lead">
        {assessment
          ? "Настройки входа и активные почтовые адреса."
          : "Ваши маски, письма и рекомендации."}
      </p>
      {!demo && <RenewalNotice rows={space.reminders||[]}/>}
      {space.forwarding.inbound_paused && (
        <div className="mail-status" role="status">
          <Icon name="MailWarning" size={16} />
          Приём почты приостановлен. Можно создавать адреса и сохранять пароли.
        </div>
      )}
      <div className="dashboard-grid">
        <article className="box gauge-box">
          <Gauge
            label={showChecks ? enabled+" из 2" : mfa ? "Включена" : "Включите"}
            sub={showChecks?"Настройки защиты":"Двухфакторная защита"}
            angle={showChecks ? (enabled-1)*68 : mfa ? 50 : -35}
          />
          <a href={prefix + (showChecks && mfa && !space.privateVault ? "settings" : "security")} className="app-btn dark">
            {mfa ? "Настройки защиты" : "Усилить защиту"}
          </a>
        </article>
        <article className="box day-box">
          <div className="between">
            <h2>За последние 30 дней</h2>
            <Icon name="ChartNoAxesCombined" size={23} />
          </div>
          <div className="between count-link">
            {[
              ["cards", "масок"],
              ["inbox", "не прочитано"],
              ["mail", "кодов"],
            ].map(([key, title], i) => (
              <a key={key} href={prefix + key}>
                <b>{values[i].at(-1)}</b>
                <span>{title}</span>
              </a>
            ))}
          </div>
          <Activity values={values} />
          {space.nextCursor && <p className="subtle">Учтены только загруженные письма.</p>}
        </article>
      </div>
      {assessment && !demo && <Protection space={space}/>}
      {assessment ? (
        <article className="box">
          <div className="between">
            <h2>Ваши адреса</h2>
            <span className="demo-chip">Активны · {active.length}</span>
          </div>
          <p className="lead">
            Проверьте, где вы ещё пользуетесь этими адресами. Ненужные маски можно отключить в
            настройках связи.
          </p>
          {space.identities.map((c) => (
            <button key={c.id} className="dash-row" onClick={() => openCard(c)}>
              <ServiceLogo contact={c} />
              <div className="grow">
                <strong>{c.label}</strong>
                <p>
                  {c.email_alias.state === "active" ? "Активен" : "Отключён"}
                  {c.email_alias.forwarding_effective ? " · Включена пересылка" : ""}
                </p>
              </div>
              <Icon name="ChevronRight" size={17} />
            </button>
          ))}
        </article>
      ) : (
        <article className="box">
          <div className="between">
            <h2>Новые сообщения</h2>
            <a href={prefix + "inbox"} className="small textlink">
              Все входящие
            </a>
          </div>
          {incoming.length ? (
            incoming.slice(0, 3).map((m) => {
              const c = space.identities.find((c) => c.id === m.identity_id);
              return (
                <button key={m.id} className="dash-row" onClick={() => openLetter(m)}>
                  <ServiceLogo contact={c} />
                  <div className="grow">
                    <strong className="ell">{c?.label || m.sender}</strong>
                    <p className="ell">{m.subject || "Без темы"}</p>
                  </div>
                  <small>{dateLabel(m.created_at)}</small>
                  <Icon name="ChevronRight" size={17} />
                </button>
              );
            })
          ) : (
            <p className="lead">Писем пока нет.</p>
          )}
        </article>
      )}
      <div className="row wrap">
        <button className="app-btn dark" onClick={create}>
          <Icon name="Plus" size={17} />
          Новая маска
        </button>
        <a href="#extension" className="app-btn">
          Расширение
        </a>
        <a href="#import" className="app-btn">
          Перенос из CSV
        </a>
        <a href="#guide" className="app-btn">
          Как это работает
        </a>
      </div>
      {!assessment && !!recent.length && (
        <article className="box recent-masks">
          <div className="between">
            <h2>Мои маски</h2>
            <a className="small textlink" href={prefix + "cards"}>
              Все маски
            </a>
          </div>
          {recent.map((c) => (
            <button className="dash-row" key={c.id} onClick={() => openCard(c)}>
              <ServiceLogo contact={c} />
              <div className="grow">
                <strong>{c.label}</strong>
                <p>{c.site_host || "Почтовый контакт"}</p>
              </div>
              <Icon name="ChevronRight" />
            </button>
          ))}
        </article>
      )}
    </div>
  );
}

const checks: [string, string, SymbolName][] = [
  [
    "Общая почта в открытом доступе",
    "У магазина и форума совпадает адрес для связи.",
    "MailWarning",
  ],
  ["Одинаковые пароли", "Два профиля используют одну комбинацию.", "KeyRound"],
  ["Устаревший номер", "В старой анкете остался номер телефона.", "Phone"],
];
function Monitor() {
  const [done, setDone] = useState<number[]>([]);
  return (
    <>
      <p className="lead">Пример отчёта. Поиск по реальным базам отключён.</p>
      <div className="box monitor">
        <span>Осталось проверить</span>
        <strong>{checks.length - done.length}</strong>
        <Trend />
      </div>
      <div className="box">
        {checks.map(([h, p, i], n) => (
          <div className="dash-row check-row" key={h}>
            <Icon name={i} size={23} />
            <div className="grow">
              <b>{h}</b>
              <p>{p}</p>
            </div>
            <button
              className={"app-btn " + (done.includes(n) ? "done" : "")}
              onClick={() =>
                setDone(done.includes(n) ? done.filter((k) => k !== n) : [...done, n])
              }
            >
              {done.includes(n) ? (
                <>
                  <Icon name="Check" size={17} />
                  Готово
                </>
              ) : (
                "Проверить"
              )}
            </button>
          </div>
        ))}
      </div>
    </>
  );
}
function VirtualCard() {
  const [limit, change] = useState(5000),
    [paused, toggle] = useState(false);
  return (
    <>
      <p className="lead">
        Пример управления расходами. Без реального выпуска карт и платежей.
      </p>
      <div className="dashboard-grid">
        <div className="box demo-card">
          <Plastic paused={paused} />
        </div>
        <div className="box spend">
          <h2>Лимит на месяц</h2>
          <b>{limit.toLocaleString("ru-RU")} ₽</b>
          <input
            type="range"
            min="1000"
            max="20000"
            step="500"
            value={limit}
            onChange={(e) => change(Number(e.target.value))}
            aria-label="Лимит на месяц"
          />
          <p>Подписки · последние 30 дней</p>
          <button className="app-btn dark" onClick={() => toggle(!paused)}>
            <Icon name="LockKeyhole" size={17} />
            {paused ? "Возобновить" : "Приостановить"}
          </button>
        </div>
      </div>
      <div className="box">
        <h2>Подписки</h2>
        {["Кинопоиск", "Okko"].map((name, i) => (
          <div key={name} className="dash-row">
            <ServiceLogo name={name} />
            <div className="grow">
              <b>{name}</b>
              <p>Ежемесячный платёж</p>
            </div>
            <b>{i ? "199" : "299"} ₽</b>
          </div>
        ))}
      </div>
    </>
  );
}
export function Preview({
  page,
  space,
  demo,
  phone,
}: {
  page: Page;
  space: Space;
  demo: boolean;
  phone: (id: string) => void;
}) {
  const lab = space.phoneLab && !demo;
  const tel = page === "sms" || page === "calls";
  return (
    <div className="inside">
      <div className="between">
        <h1>{pages[page]}</h1>
        <span className="demo-chip">{tel && lab ? "Учебный режим" : "Идея"}</span>
      </div>
      {page === "watch" ? (
        <Monitor />
      ) : page === "pay" ? (
        <VirtualCard />
      ) : (
        <>
          <p className="lead">
            {lab
              ? "Выберите маску, чтобы открыть учебную линию."
              : "Пример работы с номером. Оператор для пилота пока не подключён, настоящие звонки и SMS недоступны."}
          </p>
          <div className="box">
            {lab ? (
              space.identities.length ? (
                space.identities.map((c) => (
                  <button className="dash-row" key={c.id} onClick={() => phone(c.id)}>
                    <ServiceLogo contact={c} />
                    <div className="grow">
                      <b>{c.label}</b>
                      <p>{c.site_host || "Учебная линия"}</p>
                    </div>
                    <Icon name="ChevronRight" />
                  </button>
                ))
              ) : (
                <p>Сначала создайте маску.</p>
              )
            ) : page === "sms" ? (
              <>
                <div className="dash-row">
                  <ServiceLogo name="Avito" />
                  <div className="grow">
                    <b>Код для входа</b>
                    <p>Пример сообщения с подтверждением.</p>
                  </div>
                  <CodeButton code="381905" />
                </div>
                <div className="dash-row">
                  <ServiceLogo name="Telegram" />
                  <div className="grow">
                    <b>Подтверждение устройства</b>
                    <p>Учебное сообщение.</p>
                  </div>
                  <CodeButton code="914502" />
                </div>
              </>
            ) : (
              <>
                {["Wildberries", "Додо Пицца"].map((name, i) => (
                  <div key={name} className="dash-row">
                    <ServiceLogo name={name} />
                    <div className="grow">
                      <b>{name}</b>
                      <p>{i ? "Пропущенный звонок" : "Входящий звонок · 2 мин 18 с"}</p>
                    </div>
                    <Icon name="PhoneCall" />
                  </div>
                ))}
              </>
            )}
          </div>
        </>
      )}
      <a href={demo ? "#demo/cards" : "#app/cards"} className="app-btn dark">
        К моим маскам
      </a>
    </div>
  );
}
