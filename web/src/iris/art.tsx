import type { Feature } from "./content";
import { Mark, Gauge, Icon, Pic, Plastic, Trend } from "./parts";

export function PhoneScreen({ report = false }: { report?: boolean }) {
  return (
    <div className="app-shot">
      <div className="phone-status">
        <b>09:41</b>
        <i />● ▰
      </div>
      <div className="phone-bar">
        <Icon name="House" size={14} /> Твин
        <span>
          <Icon name="Settings" size={14} />
        </span>
      </div>
      <b>{report ? "Отчёт за месяц" : "Привет, Мила!"}</b>
      <p>
        {report ? "Обнаруженные и закрытые утечки" : "Почта, контакты и пароли под защитой."}
      </p>
      {report ? (
        <>
          <span className="phone-big">24</span>
          <Trend />
        </>
      ) : (
        <Gauge label="Хорошо" sub="1 рекомендация" />
      )}
      <div className="phone-cta">{report ? "Посмотреть отчёт" : "Усилить защиту"}</div>
      <b>Активность</b>
      <small>За последние 30 дней</small>
      <article>
        <span>24</span> скрытых адреса
      </article>
      <article>
        <span>6</span> кодов получено
      </article>
    </div>
  );
}

const art = {
  cafe: (
    <>
      <Pic name="cafe" />
      <div className="glass small-form">
        <b>
          <Icon name="ContactRound" size={16} /> Регистрация
        </b>
        <span>Почта</span>
        <em>Создать адрес</em>
        <span>Пароль</span>
        <strong>Продолжить</strong>
      </div>
    </>
  ),
  mobile: (
    <div className="in-hand">
      <Pic name="phone" />
      <PhoneScreen report />
    </div>
  ),
  caller: (
    <>
      <Pic name="caller" />
      <div className="glass lower">
        <b>
          <Icon name="PhoneCall" /> Фильтр звонков <span className="knob yes" />
        </b>
        <p>Поступают только звонки из списка контактов.</p>
      </div>
    </>
  ),
  mail: (
    <>
      <Pic name="couple" />
      <div className="glass lower">
        <b>
          <Icon name="MailCheck" /> Новое письмо
        </b>
        <p>Код подтверждения</p>
        <strong className="between">
          614 208 <Icon name="Copy" />
        </strong>
      </div>
    </>
  ),
  vault: (
    <>
      <Pic name="man" />
      <div className="glass lower">
        <b>
          <Icon name="KeyRound" /> Пароль для магазина
        </b>
        <p className="between">
          •••••••••••••• <Icon name="EyeOff" size={16} />
        </p>
        <i className="pw-good"></i>
      </div>
    </>
  ),
  laptop: (
    <>
      <Pic name="laptop" />
      <div className="glass browser-tag">
        <b>
          <Mark /> Заполнить с Твином
        </b>
        <p>shop.68@twin.example</p>
      </div>
    </>
  ),
  safe: (
    <>
      <Pic name="hero" />
      <div className="glass browser-tag">
        <b>
          <Icon name="Fingerprint" size={32} /> Разблокировано
        </b>
        <p>Это устройство</p>
      </div>
    </>
  ),
  import: (
    <>
      <Pic name="lilac" />
      <div className="glass lower">
        <b>
          <Icon name="FileSpreadsheet" /> Chrome.csv
        </b>
        <p>6 карточек · 1 повтор</p>
        <i className="pw-good"></i>
      </div>
    </>
  ),
  pay: (
    <div className="card-bg">
      <Plastic />
    </div>
  ),
};
export function FeatureArt({ type }: { type: Feature["art"] }) {
  return (
    <div className={"feature-art art-" + type} aria-hidden="true">
      {art[type]}
    </div>
  );
}

function RiskWarning() {
  return (
    <svg className="risk-warning" viewBox="0 0 32 30" aria-hidden="true">
      <path
        fill="currentColor"
        fillRule="evenodd"
        d="M12.78 3.46a3.7 3.7 0 0 1 6.44 0L30.5 23.3a3.7 3.7 0 0 1-3.22 5.53H4.72A3.7 3.7 0 0 1 1.5 23.3ZM14.75 10a1.25 1.25 0 0 1 2.5 0v7a1.25 1.25 0 0 1-2.5 0ZM16 20.8a1.55 1.55 0 1 0 0 3.1 1.55 1.55 0 1 0 0-3.1Z"
      />
    </svg>
  );
}

export function RiskArt({ index }: { index: number }) {
  if (index === 0)
    return (
      <div className="scattered">
        {[
          "t.me · msk@mail.example",
          "MILA VOLKOVA",
          "Подписка · •• 4237",
          "MILA · work",
          "•••• •••• 3412",
        ].map((s, j) => (
          <div key={s}>
            <span className="twocirc" />
            {s}
            <i>•••• &nbsp; •••• &nbsp; {5221 - j * 41}</i>
          </div>
        ))}
        <span className="alert-badge">
          <RiskWarning />
        </span>
      </div>
    );
  if (index === 1)
    return (
      <div className="fake-message">
        <div className="row">
          <i>Б</i>
          <div className="grow">
            Банк Онлайн<small>Сообщения · Сейчас</small>
          </div>
          <RiskWarning />
        </div>
        <p>Ваш счёт временно заблокирован. Подтвердите личность, чтобы вернуть доступ.</p>
        <span>bank-check.example/login</span>
        <aside className="row">
          <Icon name="TriangleAlert" size={18} />
          <small>До блокировки карты осталось 15 минут</small>
        </aside>
      </div>
    );
  return (
    <div className="tracking-map">
      <svg
        viewBox="0 0 300 216"
        fill="none"
        stroke="var(--shine)"
        strokeWidth="1.5"
        aria-hidden="true"
      >
        <path d="M56 82.5V147Q56 159 68 159H95.5 M247 82.5V98Q247 108 237 108H127Q113 108 113 122V133.5" />
        <circle cx="150" cy="95" r="19" fill="var(--plum)" />
      </svg>
      <div>
        <Icon name="House" size={18} />
        Дом
      </div>
      <div>
        <Icon name="BriefcaseBusiness" size={18} />
        Офис
      </div>
      <div>
        <Icon name="Dumbbell" size={18} />
        Зал
      </div>
      <i></i>
      <i></i>
      <i></i>
      <em>
        <Icon name="Eye" size={24} />
      </em>
    </div>
  );
}
