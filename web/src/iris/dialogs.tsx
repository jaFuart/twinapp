import { useState } from "react";
import { AuthView, type AuthMode } from "../auth-view";
import { ExtensionSettings } from "../extension";
import { Guide, Modal } from "../ui";
import { type Actions } from "../detail";
import type { Identity, Message } from "../data";
import { Brand, Gauge, Icon, type SymbolName } from "./parts";
import { sampleNumber } from "./content";
import { PhoneScreen } from "./art";
import { matches, type Organizer } from "./cards";
import { offline } from "./navigation";

export function SignIn({
  mode,
  token,
  login,
  continueWith,
  account,
}: {
  mode: AuthMode;
  token?: string;
  login: () => Promise<void>;
  continueWith?: string;
  account: boolean;
}) {
  const [title, change] = useState(mode === "register" ? "Создать аккаунт" : "Вход в Твин");
  const registering = title === "Создать аккаунт";
  const [revision, reset] = useState(0);
  const heading = registering
    ? "Создать профиль Твина"
    : title === "Вход в Твин"
      ? "Войти в Твин"
      : title;
  return (
    <main className="auth ds-land">
      <div className="between">
        <Brand />
        <a
          href={registering ? "#login" : "#signup"}
          className="pill outline mini"
          onClick={() => reset((n) => n + 1)}
        >
          {registering ? "Вход" : "Регистрация"}
        </a>
      </div>
      <div className="tw-auth-grid">
      <div className="auth-core">
        <h1 className="serif">{heading}</h1>
        {continueWith && <p className="auth-next">{continueWith}</p>}
        <AuthView
          key={revision}
          initial={mode}
          token={token}
          onLogin={login}
          changeTitle={change}
        />
        {!token && (
          <>
            <div className="or">или</div>
            <a href={account ? "#app/home" : "#demo/home"} className="pill outline large">
              <Icon name={account ? "Grid2X2" : "CircleUserRound"} />
              {account ? "Открыть кабинет" : "Посмотреть демо"}
            </a>
            <div className="auth-hint">
              {account ? "Вы уже вошли в Твин." : "В деморежиме используются только примеры."}
            </div>
          </>
        )}
      </div>
      </div>
    </main>
  );
}

type InfoKind = "about" | "privacy" | "guide" | "platforms" | "extension" | "sample";
const infoTitles: Record<InfoKind, string> = {
  about: "О Твине",
  privacy: "Приватность",
  platforms: "Твин на телефоне",
  guide: "Как работает Твин",
  extension: "Расширение",
  sample: "Проверка номера",
};
export function Info({ kind, a }: { kind: InfoKind; a: Actions }) {
  return (
    <Modal title={offline && kind === "about" ? "Демо Твина" : infoTitles[kind]} onClose={a.close} className="info-modal">
      {kind === "guide" ? (
        <Guide />
      ) : kind === "extension" ? (
        <ExtensionSettings demo={a.demo} notify={a.notify} />
      ) : (
        <div className="prose">
          {offline && kind === "about" ? (
            <>
              <p>Здесь можно проверить, как Твин работает с аккаунтами. Адреса и письма вымышлены. Отправка писем и платежи отключены.</p>
              <ol>
                <li>Откройте «Коды» на пульте и найдите письмо с кодом входа.</li>
                <li>Проверьте повтор пароля в разделе «Защита».</li>
                <li>Посмотрите расходы за месяц в «Подписках».</li>
              </ol>
              <p>Используйте только тестовые данные. Изменения карточек остаются в текущей вкладке. В меню профиля можно начать заново.</p>
              <a className="app-btn dark" href="#demo/home">В демо-кабинет</a>
            </>
          ) : offline && kind === "privacy" ? (
            <>
              <p>Эта версия открывается без учётной записи и не отправляет поля форм на сервер. Не вводите личные данные и настоящие пароли.</p>
              <p>Карточки и письма доступны в этой вкладке. Оформление сохраняется в браузере. При копировании текст попадает в системный буфер обмена.</p>
              <button className="app-btn dark" onClick={a.close}>Понятно</button>
            </>
          ) : kind === "about" ? (
            <>
              <p>
                Твин помогает регистрироваться на сайтах с отдельным адресом и хранить данные
                для входа в одной карточке.
              </p>
              <ol>
                <li>Создайте маску и скопируйте адрес на сайт.</li>
                <li>Сгенерируйте пароль в разделе «Вход».</li>
                <li>Откройте письмо в кабинете и скопируйте код.</li>
              </ol>
              <p>
                Пока идёт пилот, используйте тестовые данные. Доступность почты зависит от
                настроек сервера.
              </p>
              <a className="app-btn dark" href="#app/cards">
                Открыть кабинет
              </a>
            </>
          ) : kind === "privacy" ? (
            <>
              <p>
                Твин шифрует пароли сайтов на вашем устройстве. Сервер получает зашифрованные
                данные. Сохраните копию ключа отдельно.
              </p>
              <p>
                Адреса, логины и тексты писем обрабатываются сервером. Не используйте пилот для
                чувствительной переписки.
              </p>
              <p>
                Браузер запоминает оформление, категории и отметки масок. Данные деморежима
                остаются в текущей вкладке. Скопированные значения попадают в системный буфер
                обмена.
              </p>
              <button className="app-btn dark" onClick={a.close}>
                Понятно
              </button>
            </>
          ) : kind === "platforms" ? (
            <>
              <div className="platform">
                <PhoneScreen />
              </div>
              <p>
                <b>Android</b> · Маски, уведомления о кодах, автозаполнение и разблокировка по
                биометрии.
              </p>
              <p>
                <b>iOS</b> · Пилотная версия. Для установки на устройство нужна подпись.
              </p>
              <p>Веб-версию можно открыть в браузере телефона и добавить на главный экран.</p>
              <a href={offline ? "#demo/cards" : "#app/cards"} className="app-btn dark">
                Открыть веб-версию
              </a>
            </>
          ) : (
            <>
              <p>Пример отчёта. Используется только вымышленный номер.</p>
              <div className="scan-summary">
                <div className="row">
                  <Icon name="Phone" />
                  {sampleNumber}
                </div>
                <Gauge label="3 сайта" sub="один номер" />
              </div>
              <p>
                Этот номер указан в анкете, объявлениях и профиле покупателя. Посмотрите, какие
                данные стоит разделить.
              </p>
              <a href="#app/scan" className="app-btn dark full">
                Уровень защиты
              </a>
            </>
          )}
        </div>
      )}
    </Modal>
  );
}

export function Profile({ a, logout, restartDemo }: { a: Actions; logout: () => Promise<void>; restartDemo: () => void }) {
  const [reset, confirmReset] = useState(false);
  const [busy, wait] = useState(false),
    [error, fail] = useState("");
  const items: [SymbolName, string, string][] = [
    ["Settings", "Настройки", "settings"],
    ["ShieldCheck", "Безопасность", "security"],
    ["CreditCard", "Тариф и лимиты", "plans"],
    ["FileSpreadsheet", "Перенос из Chrome", "#import"],
    ["Puzzle", "Расширение", "#extension"],
    ["Palette", "Оформление", "#design"],
    ["BookOpen", "Как это работает", "#guide"],
    ["Globe", "Вернуться на сайт", "#site"],
  ];
  return (
    <Modal title={a.demo ? "Демо-профиль" : "Мой профиль"} onClose={a.close}>
      <p className="dlg-desc">
        {a.demo ? "Примеры в этой вкладке" : a.space.email} · {a.space.subscription.name}
      </p>
      <div className="account-list">
        {items.map(([sym, label, path]) => (
          <a
            key={path}
            className="row"
            href={path.startsWith("#") ? path : (a.demo ? "#demo/" : "#app/") + path}
            onClick={a.close}
          >
            <Icon name={sym} />
            {label}
            <Icon name="ChevronRight" size={15} />
          </a>
        ))}
        {a.demo && (
          <button className="row" onClick={() => reset ? restartDemo() : confirmReset(true)}>
            <Icon name="RotateCcw" />
            {reset ? "Сбросить изменения в демо" : "Начать демо заново"}
            <Icon name="ChevronRight" size={15} />
          </button>
        )}
        {a.demo ? (
          !offline && <a href="#login" className="row">
            <Icon name="LogIn" />
            Войти в аккаунт
            <Icon name="ChevronRight" size={15} />
          </a>
        ) : (
          <button
            className="row"
            disabled={busy}
            onClick={async () => {
              wait(true);
              try {
                await logout();
              } catch (e) {
                fail((e as Error).message);
                wait(false);
              }
            }}
          >
            <Icon name="LogOut" />
            Выйти из аккаунта
            <Icon name="ChevronRight" size={15} />
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </Modal>
  );
}

export function Find({
  a,
  open,
  letter,
  masked,
  organizer,
}: {
  a: Actions;
  organizer: Organizer;
  open: (contact: Identity) => void;
  letter: (message: Message) => void;
  masked: boolean;
}) {
  const [search, type] = useState("");
  const q = search.toLowerCase().trim();
  const cards = a.space.identities
    .filter((c) => organizer.get(c).folder === "active" && matches(c, q))
    .slice(0, 8);
  const messages = a.space.messages
    .filter((m) => [m.subject, m.sender].some((v) => v.toLowerCase().includes(q)))
    .slice(0, 6);
  return (
    <Modal title="Поиск по кабинету" onClose={a.close}>
      <div className="search-panel">
        <label className="search-box">
          <Icon name="Search" />
          <input
            aria-label="Запрос для поиска"
            autoFocus
            placeholder="Маска, адрес или тема письма"
            value={search}
            onChange={(e) => type(e.target.value)}
          />
        </label>
        <h3>Маски</h3>
        {cards.map((c) => (
          <button key={c.id} className="search-result" onClick={() => open(c)}>
            <Icon name="ContactRound" />
            <span>
              {c.label}
              <small>{masked ? "••••@••••" : c.email_alias.address}</small>
            </span>
            <Icon name="ChevronRight" size={15} />
          </button>
        ))}
        {!cards.length && <p className="muted">Совпадений нет.</p>}
        <h3>Письма</h3>
        {messages.map((m) => (
          <button key={m.id} className="search-result" onClick={() => letter(m)}>
            <Icon name="Mail" />
            <span>{m.subject || "Без темы"}</span>
            <Icon name="ChevronRight" size={15} />
          </button>
        ))}
        {!messages.length && <p className="muted">Совпадений нет.</p>}
      </div>
    </Modal>
  );
}
