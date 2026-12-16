import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Catalog, demoCatalog } from "../data";
import { Modal } from "../ui";
import { Brand, Icon, Mark, Gauge, Pic, ServiceLogo, Tool, type SymbolName } from "./parts";
import { RiskArt, FeatureArt, PhoneScreen } from "./art";
import {
  features,
  isIdea,
  questions,
  steps,
  risks,
  episodes,
  sampleNumber,
  type Feature,
} from "./content";
import type { Design } from "./appearance";

type MenuItem = [SymbolName, string, string, string];
const resources: MenuItem[] = [
  ["Play", "Твин в деле", "Короткие истории", "stories"],
  ["Puzzle", "Расширение", "Установить в браузер", "extension"],
  ["BookOpen", "Вопросы и ответы", "Маски, пароли и вход", "help"],
  ["Smartphone", "На телефоне", "Сценарии для iOS и Android", "platforms"],
  ["FileSpreadsheet", "Перенос паролей", "Импорт файла из Chrome", "import"],
  ["ShieldCheck", "Безопасность", "Разблокировка хранилища", "feature/safe"],
];
const about: MenuItem[] = [
  ["Layers", "Как это работает", "Три шага к приватности", "steps"],
  ["LifeBuoy", "О проекте", "Что умеет Твин", "about"],
  ["Palette", "Оформление", "Палитра и набор функций", "design"],
];
function MenuTiles({ items }: { items: MenuItem[] }) {
  return (
    <div className="menu-tiles">
      {items.map(([symbol, name, hint, url]) => (
        <a key={url} className="menu-entry" href={"#" + url}>
          <span className="menu-pin">
            <Icon name={symbol} size={21} />
          </span>
          <div>
            {name} {isIdea(url.split("/")[1]) && <small>Идея</small>}
            <p>{hint}</p>
          </div>
        </a>
      ))}
    </div>
  );
}
function Header({
  shown,
  plans,
  account,
}: {
  shown: Feature[];
  plans: boolean;
  account: boolean;
}) {
  const [menu, open] = useState("");
  const bar = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!menu) return;
    const dismiss = (e: Event) => {
      if (e.target instanceof Node && !bar.current?.contains(e.target)) open("");
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") open("");
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [menu]);
  const item = (key: string, name: string) => (
    <button
      className="nav-link"
      onClick={() => open(menu === key ? "" : key)}
      aria-controls="mega"
      aria-expanded={menu === key}
    >
      {name}
      <Icon name="ChevronDown" size={16} />
    </button>
  );
  const mobile = menu === "mobile";
  return (
    <header
      ref={bar}
      className="masthead"
      onClick={(e) => {
        if (e.target instanceof Element && e.target.closest("a")) open("");
      }}
    >
      <div className="promo">
        <div className="frame">
          <span>
            Создавайте адреса<span className="promo-more"> прямо на сайте</span>
          </span>{" "}
          <a href="#extension">с расширением Твина</a>
        </div>
      </div>
      <div className="nav-wrap">
        <div className="frame navbar">
          <Brand />
          <nav className="links" aria-label="Основное меню">
            {item("features", "Возможности")}
            {item("resources", "Ресурсы")}
            <a href="#plans" className={"nav-link " + (plans ? "here" : "")}>
              Тарифы
            </a>
            {item("about", "О Твине")}
            <a href="#app/cards" className="pill solid mini enter-now">
              Кабинет
            </a>
          </nav>
          <div className="nav-right row">
            <a className="pill outline nav-login" href={account ? "#app/settings" : "#login"}>
              {account ? "Профиль" : "Вход"}
            </a>
            <a href={account ? "#new" : "#signup"} className="pill primary">
              Начать
            </a>
            <Tool
              className="burger"
              name={mobile ? "X" : "Menu"}
              size={23}
              label="Меню"
              onClick={() => open(mobile ? "" : "mobile")}
              aria-controls="mega"
              aria-expanded={mobile}
            />
          </div>
        </div>
      </div>
      <div id="mega" hidden={!menu}>
        <div className="frame">
          {mobile && (
            <div className="mobile-links">
              <a href="#app/cards">Кабинет</a>
              <a href={account ? "#app/settings" : "#login"}>{account ? "Профиль" : "Вход"}</a>
              <a href="#plans">Тарифы</a>
              <a href="#design">Оформление</a>
            </div>
          )}
          {(menu === "features" || mobile) && (
            <>
              <MenuTiles
                items={shown.map((f) => [f.symbol, f.title, f.sub, "feature/" + f.key])}
              />
              <a href="#gallery" className="pill mini outline">
                Все функции
              </a>
            </>
          )}
          {mobile && <hr />}
          {(menu === "resources" || mobile) && <MenuTiles items={resources} />}
          {(menu === "about" || mobile) && <MenuTiles items={about} />}
        </div>
      </div>
    </header>
  );
}
type QuickProps = { scan: boolean; create: (site: string) => void };
function AddressBar({ dark = false, scan, create }: QuickProps & { dark?: boolean }) {
  return (
    <div className={"quick-area " + (dark ? "quick-dark" : "")}>
      <form
        className="quick"
        onSubmit={(e) => {
          e.preventDefault();
          create(String(new FormData(e.currentTarget).get("website") || ""));
        }}
      >
        <span className={"tiny-world" + (scan ? " flag" : "")}>
          <Icon name={scan ? "Phone" : "Globe"} size={scan ? 18 : 32} />
        </span>
        {scan ? (
          <button
            type="submit"
            className="scan-sample"
            aria-label="Открыть демопроверку номера"
          >
            {sampleNumber}
          </button>
        ) : (
          <input
            type="text"
            inputMode="url"
            autoComplete="off"
            name="website"
            maxLength={70}
            spellCheck={false}
            aria-label="Название или адрес сайта"
            placeholder="Адрес сайта"
          />
        )}
        <button
          type="submit"
          className="round next"
          aria-label={scan ? "Показать пример проверки" : "Создать маску"}
          title={scan ? "Открыть пример отчёта" : "Создать маску"}
        >
          <Icon name="ChevronRight" size={18} />
        </button>
      </form>
      <details>
        <summary>
          {scan ? "Как работает демопроверка номера" : "Как работает создание адреса"}
          <Icon name="ChevronDown" size={15} />
        </summary>
        <p>
          {scan
            ? "Пример отчёта по вымышленному номеру. Поиск по реальным базам отключён."
            : "Укажите сайт и войдите в Твин. Проверьте название и подтвердите создание адреса. Пароль можно сгенерировать в разделе «Вход» вашей маски."}
        </p>
      </details>
    </div>
  );
}
const motion = () => !matchMedia("(prefers-reduced-motion: reduce)").matches;
function Hero({ scan, create }: QuickProps) {
  const [index, select] = useState(0),
    [play, setPlay] = useState(motion);
  const photo = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!play) return;
    const timer = setInterval(() => {
      if (
        !document.hidden &&
        !document.querySelector("dialog[open],#mega:not([hidden])") &&
        window.scrollY < 720 &&
        !photo.current?.matches(":hover, :focus-within")
      )
        select((i) => (i + 1) % 3);
    }, 8500);
    return () => clearInterval(timer);
  }, [play, index]);
  return (
    <section className="frame hero" aria-label="Знакомство с Твином">
      <div className="hero-copy">
        <h1 className="headline">
          Защита от спама,
          <br />
          слежки и кражи
          <br />
          личных данных.
        </h1>
        <div className="hero-intro">
          <strong>
            {scan ? "Проверьте, где виден ваш номер." : "Оставьте личную почту при себе."}
          </strong>
          <p>
            {scan
              ? "Посмотрите на примере, как по номеру телефона можно связать ваши профили на разных сайтах."
              : "Введите название сайта, и Твин создаст для него отдельный адрес и надёжный пароль."}
          </p>
        </div>
        <AddressBar scan={scan} create={create} />
      </div>
      <div className="hero-r">
        <div className="hero-photo" ref={photo}>
          {["hero", "couple", "laptop"].map((name, i) => (
            <div
              key={name}
              className={"scene" + (index === i ? " current" : "")}
              aria-hidden={i !== index}
            >
              <Pic name={name} />
              {i === 0 ? (
                <div className="glass meter-glass">
                  <Gauge />
                </div>
              ) : i === 1 ? (
                <div className="glass float-alias">
                  <span className="serif">Новый адрес</span>
                  <div className="row">
                    <Icon name="Mail" size={15} /> cafe.32@twin.example <Mark />
                  </div>
                </div>
              ) : (
                <div className="glass float-alias">
                  <span className="serif">Код из письма</span>
                  <div className="row">
                    <Icon name="MailCheck" size={15} />
                    <b>614 208</b>
                    <Icon name="Copy" size={15} />
                  </div>
                </div>
              )}
            </div>
          ))}
          <div className="hero-controls">
            {[0, 1, 2].map((i) => (
              <button
                key={i}
                data-act="frame"
                onClick={() => select(i)}
                aria-label={"Кадр " + (i + 1)}
                aria-pressed={i === index}
              />
            ))}
            <Tool
              onClick={() => setPlay(!play)}
              name={play ? "Pause" : "Play"}
              label={play ? "Приостановить слайды" : "Включить слайды"}
              size={13}
            />
          </div>
        </div>
      </div>
    </section>
  );
}
function Risks(quick: QuickProps) {
  const [active, setActive] = useState(-1);
  function closeCard(index: number) {
    setActive((current) => (current === index ? -1 : current));
  }
  return (
    <section className="risks">
      <div className="frame">
        <div className="intro">
          <h2 className="title">
            Ваши данные попадают
            <br />в <em>чужие руки.</em>
          </h2>
          <p>
            Магазину нужен адрес для чека, сервису доставки — номер телефона. Постепенно из
            таких мелочей складывается подробный портрет вашей жизни.
          </p>
        </div>
        <div className="risk-list">
          {risks.map(([title, strong, copy], i) => (
            <button
              key={title}
              className="risk"
              type="button"
              onPointerEnter={(event) => {
                if (event.pointerType === "mouse" && window.matchMedia("(any-hover: hover)").matches)
                  setActive(i);
              }}
              onPointerLeave={(event) => {
                if (event.pointerType === "mouse") closeCard(i);
              }}
              onClick={() => setActive((current) => (current === i ? -1 : i))}
              onBlur={() => closeCard(i)}
              onKeyDown={(event) => {
                if (event.key === "Escape") closeCard(i);
              }}
              aria-label={title}
              aria-expanded={active === i}
              aria-controls={`risk-detail-${i}`}
              aria-describedby={active === i ? `risk-detail-${i}` : undefined}
            >
              <div className="risk-picture" aria-hidden="true">
                <RiskArt index={i} />
              </div>
              <div className="risk-info">
                <h3 className="serif">{title}</h3>
                <div className="expander" id={`risk-detail-${i}`} aria-hidden={active !== i}>
                  <p>
                    <b>{strong}</b> {copy}
                  </p>
                </div>
              </div>
              <i className="round" aria-hidden="true" />
            </button>
          ))}
        </div>
        <div className="risk-bottom">
          <p>
            Если в каждую форму вписывать свою основную почту, от нежелательных писем бывает
            трудно избавиться. Попробуйте дать каждому сайту отдельный адрес. Когда он станет не
            нужен, вы сможете отключить его за пару секунд.
          </p>
          <AddressBar {...quick} dark />
        </div>
      </div>
    </section>
  );
}
const compatibility: MenuItem[] = [
  ["Chrome", "Chromium", "Расширение", "extension"],
  ["Smartphone", "Android", "Приложение", "platforms"],
  ["ScanFace", "Биометрия", "На Android", "platforms"],
  ["Laptop", "Веб-версия", "На компьютере", "app/cards"],
  ["KeyRound", "Хранилище", "Пароли и коды", "feature/safe"],
];
function Steps() {
  return (
    <section className="frame steps" id="steps">
      <div className="intro">
        <h2 className="title">Твин возвращает вам контроль.</h2>
      </div>
      <div className="steps-list">
        {steps.map(({ title, href, body }) => (
          <a key={href} href={"#feature/" + href}>
            <strong>{title}</strong>
            <p>{body}</p>
          </a>
        ))}
      </div>
      <div className="twin-showcase">
        <a className="wide-shot" href="#app/cards">
          <Pic name="lilac" />
          <div className="glass-stack">
            {["Яндекс", "Ozon", "Avito"].map((t, i) => (
              <div key={t} className="glass">
                <ServiceLogo name={t} />
                <div className="grow">
                  <b>{t}</b>
                  <small>
                    <Icon name="Mail" size={14} /> {["taxi", "shop", "hello"][i]}
                    .68@twin.example
                  </small>
                  <small>
                    <Icon name="KeyRound" size={14} /> ••••••••••
                  </small>
                </div>
              </div>
            ))}
          </div>
        </a>
        <a className="phone-figure" href="#app/home">
          <div className="phone-case">
            <PhoneScreen />
          </div>
        </a>
      </div>
      <div className="compat">
        {compatibility.map(([sym, title, hint, dest]) => (
          <a key={sym} href={"#" + dest}>
            <Icon name={sym} size={39} />
            <b>{title}</b>
            <small>{hint}</small>
          </a>
        ))}
      </div>
    </section>
  );
}

function Rail({
  type,
  title,
  count,
  children,
}: {
  type: "gallery" | "stories";
  title: string;
  count: number;
  children: (index: number) => ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [index, focus] = useState(0);
  function stride(node: HTMLDivElement) {
    const [first, second] = Array.from(node.children) as HTMLElement[];
    return second ? second.offsetLeft - first.offsetLeft : node.clientWidth;
  }
  function slide(next: boolean) {
    const rail = ref.current;
    if (!rail) return;
    const max = rail.scrollWidth - rail.clientWidth,
      step = stride(rail),
      pos = rail.scrollLeft;
    const left = next
      ? pos >= max - 2
        ? 0
        : Math.min(pos + step, max)
      : pos <= 2
        ? max
        : Math.max(pos - step, 0);
    rail.scrollTo({ left, behavior: motion() ? "smooth" : "auto" });
  }
  if (!count) return null;
  return (
    <section className={"frame " + (type === "gallery" ? "feature-zone" : "stories")} id={type}>
      <div className="section-top">
        <h2 className="title">{title}</h2>
        {count > 1 && (
          <div className="carousel-btns">
            <Tool
              name="ChevronLeft"
              label="Назад"
              className="round outline"
              onClick={() => slide(false)}
            />
            <Tool
              name="ChevronRight"
              label="Вперёд"
              className="round outline"
              onClick={() => slide(true)}
            />
          </div>
        )}
      </div>
      <div
        className="rail"
        ref={ref}
        id={"rail-" + type}
        tabIndex={0}
        role="region"
        aria-label={type === "gallery" ? "Галерея функций" : "Истории"}
        onScroll={(e) => {
          if (type === "stories")
            focus(Math.round(e.currentTarget.scrollLeft / stride(e.currentTarget)));
        }}
      >
        {children(index)}
      </div>
    </section>
  );
}
function Gallery({ shown, skip }: { shown: Feature[]; skip?: string }) {
  const items = shown.filter((f) => f.key !== skip);
  return (
    <Rail
      type="gallery"
      title={skip ? "Больше возможностей Твина" : "Как Твин защищает данные?"}
      count={items.length}
    >
      {() =>
        items.map((f) => (
          <a key={f.key} className="feature-tile" href={"#feature/" + f.key}>
            <FeatureArt type={f.art} />
            <h3>
              {f.title} {isIdea(f.key) && <small>Идея</small>}
            </h3>
            <p>{f.description}</p>
          </a>
        ))
      }
    </Rail>
  );
}
function Stories() {
  const [active, setActive] = useState(-1),
    [step, next] = useState(0),
    [play, pause] = useState(motion);
  const current = episodes[active];
  useEffect(() => {
    if (!current || step >= 2 || !play) return;
    const id = setInterval(() => {
      if (!document.hidden) next((n) => Math.min(n + 1, 2));
    }, 5200);
    return () => clearInterval(id);
  }, [step, play, current]);
  const close = () => setActive(-1);
  function start(i: number) {
    setActive(i);
    next(0);
    pause(motion());
  }
  return (
    <>
      <Rail type="stories" title="Твин в деле" count={episodes.length}>
        {(index) =>
          episodes.map(({ title, pic }, i) => (
            <button
              key={title}
              onClick={() => start(i)}
              className={"story " + (i === index ? "focus" : "")}
              aria-label={"Смотреть историю «" + title + "»"}
            >
              <Pic name={pic} />
              <span className="play">
                <Icon name="Play" size={23} />
              </span>
              <strong>{title}</strong>
            </button>
          ))
        }
      </Rail>
      {current && (
        <Modal title={current.title} onClose={close} className="story-modal" custom>
          <div className="story-stage">
            <Pic name={current.pic} />
            <div className="story-shade" />
            <div className="progress-dashes">
              {current.steps.map(([title], i) => (
                <span key={title} className={i <= step ? "lit" : ""} />
              ))}
            </div>
            <span className="story-label">
              {current.title} · {step + 1}/3
            </span>
            <Tool
              name="X"
              label="Закрыть"
              onClick={close}
              className="round modal-x"
              size={21}
            />
            <div className="story-body" aria-live="polite">
              <Icon name={current.steps[step][2]} size={38} />
              <h2 className="serif">{current.steps[step][0]}</h2>
              <p>{current.steps[step][1]}</p>
            </div>
            <div className="story-actions">
              <Tool
                name="ChevronLeft"
                label="Предыдущий кадр"
                onClick={() => {
                  if (step) next(step - 1);
                  else {
                    setActive((active + episodes.length - 1) % episodes.length);
                    next(2);
                  }
                }}
              />
              {step === 2 ? (
                <a href={"#" + current.dest} className="pill primary" onClick={close}>
                  Попробовать
                </a>
              ) : (
                <Tool
                  name={play ? "Pause" : "Play"}
                  label={play ? "Приостановить" : "Продолжить"}
                  onClick={() => pause(!play)}
                />
              )}
              <Tool
                name="ChevronRight"
                label={step === 2 ? "Следующая история" : "Следующий кадр"}
                onClick={() =>
                  step === 2 ? start((active + 1) % episodes.length) : next(step + 1)
                }
              />
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
function Community() {
  const [index, choose] = useState(0);
  return (
    <section className="frame numbers">
      <div className="people">
        {["lilac", "man", "caller", "cafe", "hero", "podcast", "couple", "laptop"].map(
          (k, i) => (
            <div key={k} className={"face face-" + i}>
              <Pic name={k} />
            </div>
          ),
        )}
        <h2 className="title">
          Один Твин для ваших
          <br />
          повседневных дел
        </h2>
        <a href="#app/cards" className="pill solid">
          Попробовать
        </a>
      </div>
      <div className="numbers-grid">
        {[
          ["1", "сайт", "одна маска для каждой регистрации"],
          ["2", "поля", "для пароля заполнит расширение"],
          ["6", "цифр", "кода из письма в один клик"],
        ].map(([n, unit, text]) => (
          <div key={n}>
            <b>
              {n}
              <br />
              {unit}
            </b>
            <p>{text}</p>
          </div>
        ))}
      </div>
      <div className="questions" id="help">
        <div className="question-track">
          {[-1, 0, 1].map((n) => {
            const id = (index + n + questions.length) % questions.length;
            const [q, a, href, action] = questions[id];
            return n === 0 ? (
              <article key={n} aria-live="polite">
                <span className="quote-mark">
                  <Icon name="MessageCircle" size={26} />
                </span>
                <h3>{q}</h3>
                <p>{a}</p>
                <a href={"#" + href} className="textlink">
                  {action} <Icon name="ArrowUpRight" size={15} />
                </a>
              </article>
            ) : (
              <button
                key={n}
                className="next-question"
                onClick={() => choose(id)}
                aria-label={n === 1 ? "Следующий вопрос" : "Предыдущий вопрос"}
              >
                <Icon name="MessageCircle" size={25} />
                <span>{q}</span>
              </button>
            );
          })}
        </div>
        <div className="pips">
          {questions.map(([q], i) => (
            <button
              key={q}
              onClick={() => choose(i)}
              aria-label={"Вопрос " + (i + 1)}
              aria-pressed={i === index}
            />
          ))}
        </div>
      </div>
    </section>
  );
}
function Tail(quick: QuickProps) {
  return (
    <section className="frame closing">
      <div className="closing-text">
        <div className="row stamp">
          <Icon name="ShieldCheck" size={21} /> Твин · Пилот
        </div>
        <h2 className="title">Ваши контакты принадлежат вам.</h2>
        <p>Выбирайте, кому оставить личную почту, а кому дать временный адрес.</p>
        <strong>
          {quick.scan
            ? "Посмотрите пример проверки номера."
            : "Попробуйте создать первую маску."}
        </strong>
        <AddressBar {...quick} />
      </div>
      <div className="closing-pic">
        <Pic name="man" />
      </div>
    </section>
  );
}
const links: [string, ...[string, string][]][] = [
  [
    "Продукт",
    ["Тарифы", "plans"],
    ["Возможности", "gallery"],
    ["Как это работает", "steps"],
    ["Безопасность", "feature/safe"],
  ],
  [
    "О Твине",
    ["О проекте", "about"],
    ["Сценарии", "stories"],
    ["Вопросы", "help"],
    ["Деморежим", "demo/cards"],
  ],
  [
    "Приложения",
    ["Веб-версия", "app/cards"],
    ["Android", "platforms"],
    ["iOS", "platforms"],
    ["Расширение", "extension"],
  ],
  [
    "Кабинет",
    ["Маски", "app/cards"],
    ["Входящие", "app/inbox"],
    ["Импорт из CSV", "import"],
    ["Настройки", "app/settings"],
  ],
  [
    "Помощь",
    ["Оформление", "design"],
    ["Войти", "login"],
    ["Приватность", "privacy"],
    ["Как пользоваться", "guide"],
  ],
];
function Footer(quick: QuickProps) {
  return (
    <footer className="footer">
      <div className="foot-top">
        <div className="foot-logo">
          <Brand />
        </div>
        <div className="foot-sub">
          <div>
            <h2 className="serif">
              Попробуйте Твин
              <br />
              на своём примере.
            </h2>
            <AddressBar {...quick} dark />
          </div>
        </div>
      </div>
      <div className="frame foot-list">
        {links.map(([h, ...items]) => (
          <div key={h}>
            <b>{h}</b>
            {items.map(([t, l]) => (
              <a key={t} href={"#" + l}>
                {t}
              </a>
            ))}
          </div>
        ))}
      </div>
      <div className="copyright">
        <div className="frame">
          <b>© 2026 Твин. Пилотная версия.</b>
          <p>
            Адреса, номера и сообщения на иллюстрациях приведены для примера. Доступность приёма
            писем, пересылки и ответов указана в кабинете. Маски и переписка из деморежима не
            переносятся в ваш аккаунт. В пилоте используйте тестовые данные.
          </p>
          <p>
            Разделы с пометкой «Идея» показывают возможное развитие продукта. В них нет реальных
            платежей, проверки утечек и подключения телефонных номеров.
          </p>
        </div>
      </div>
    </footer>
  );
}

function Product({ item, shown }: { item: Feature; shown: Feature[] }) {
  const list = shown.includes(item) ? shown : [item, ...shown];
  const sibling = (prev: boolean) => {
    const f = list[(list.indexOf(item) + (prev ? -1 : 1) + list.length) % list.length];
    return (
      <a className="row" href={"#feature/" + f.key}>
        {prev && <Icon name="ArrowLeft" size={23} />}
        <div>
          <small>{prev ? "Назад" : "Далее"}</small>
          {f.title}
        </div>
        {!prev && <Icon name="ArrowRight" size={23} />}
      </a>
    );
  };
  return (
    <>
      <div className="frame feature-nav">
        {list.length > 1 ? (
          sibling(true)
        ) : (
          <a href="#site" className="row">
            <Icon name="ArrowLeft" size={20} /> На сайт
          </a>
        )}
        <span className="pill ghost mini">
          <Icon name="Sparkle" size={13} /> {isIdea(item.key) ? "Идея" : "Функция"}
        </span>
        {list.length > 1 ? (
          sibling(false)
        ) : (
          <a className="row" href="#app/cards">
            Кабинет <Icon name="ArrowRight" size={20} />
          </a>
        )}
      </div>
      <section className="frame feature-intro">
        <div>
          <b className="serif">{item.title}</b>
          <h1 className="title">{item.headline}</h1>
          <p>{item.description}</p>
          <a className="pill large outline" href={"#" + item.target}>
            {item.cta}
          </a>
        </div>
        <FeatureArt type={item.art} />
      </section>
    </>
  );
}
function Pricing() {
  const offline =
    location.protocol === "file:" || document.documentElement.dataset.preview === "demo";
  const [cat, setCat] = useState<Catalog | undefined>(offline ? demoCatalog : undefined),
    [error, setError] = useState(""),
    [retry, refresh] = useState(0);
  useEffect(() => {
    if (offline) return;
    let valid = true;
    setError("");
    api<Catalog>("/plans")
      .then((info) => {
        if (valid) setCat(info);
      })
      .catch((e) => {
        if (valid) setError(e.message);
      });
    return () => {
      valid = false;
    };
  }, [offline, retry]);
  return (
    <section className="frame pricing">
      <h1 className="headline">Что вам подходит?</h1>
      <p>
        {offline
          ? "Пример тарифов. Для просмотра актуальных цен откройте сайт."
          : cat?.checkout_available
            ? "Почтовые тарифы пилота. Без автопродления."
            : "Почтовые тарифы пилота. Оплата пока недоступна."}
      </p>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button className="textlink" onClick={() => refresh(retry + 1)}>
            Повторить
          </button>
        </p>
      ) : !cat ? (
        <p role="status">Загружаем тарифы…</p>
      ) : (
        <div className="price-grid">
          {cat.plans.map((p) => (
            <article key={p.id}>
              <h2>{p.name}</h2>
              <strong>
                {(p.price_minor / 100).toLocaleString("ru-RU")}
                <sup>{p.currency === "RUB" ? "₽" : p.currency}</sup>
              </strong>
              <p>{p.price_minor ? "За " + p.period_days + " дней" : "Бесплатно"}</p>
              <small>{p.price_minor ? "Без автопродления" : "Без привязки карты"}</small>
              <a
                href="#app/plans"
                className={"pill large " + (p.price_minor ? "primary" : "outline")}
              >
                Посмотреть
              </a>
              <ul>
                {[
                  "Адресов — " + p.aliases,
                  "Входящих писем — " + p.incoming,
                  "Ответов — " + p.replies,
                  "Хранение писем — " + p.retention_days + " дн.",
                  "Объём — " + p.storage_mib + " МиБ",
                  "Пароли и коды из писем",
                  "Расширение для браузера",
                ].map((t) => (
                  <li key={t}>
                    <Icon name="Check" size={18} />
                    {t}
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
export function Site({
  page,
  account,
  design,
  create,
}: {
  page: string;
  account: boolean;
  design: Design;
  create: (site: string) => void;
}) {
  const { prefs, shown } = design;
  const item = page.startsWith("feature/")
    ? features.find((f) => f.key === page.split("/")[1])
    : undefined;
  const quick = { scan: prefs.scan, create };
  const plans = page === "plans";
  return (
    <div id="view">
      <Header shown={shown} plans={plans} account={account} />
      <main>
        {item ? (
          <Product item={item} shown={shown} />
        ) : plans ? (
          <Pricing />
        ) : (
          <>
            <Hero {...quick} />
            <Risks {...quick} />
            <Steps />
          </>
        )}
        <Gallery shown={shown} skip={item?.key} />
        {!item && !plans && (
          <>
            <Stories />
            <Community />
          </>
        )}
        <Tail {...quick} />
      </main>
      <Footer {...quick} />
    </div>
  );
}
