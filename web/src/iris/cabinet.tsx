import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Design } from "./appearance";
import { Brand, Icon, Switch, Tool, type SymbolName } from "./parts";
import { isMail, isSettings, pages, type Page, type Popup } from "./navigation";

type Props = {
  page: Page;
  demo: boolean;
  design: Design;
  query: string;
  search: (value: string) => void;
  popup: (name: Popup) => void;
  unread: number;
  children: ReactNode;
  phoneLab: boolean;
};
type Item = [Page, SymbolName];
export function Cabinet({
  page,
  demo,
  design,
  query,
  search,
  popup,
  unread,
  children,
  phoneLab,
}: Props) {
  const { prefs, set, enabled } = design;
  const [mobile, showMenu] = useState(false);
  const side = useRef<HTMLElement>(null),
    content = useRef<HTMLElement>(null),
    menuToggle = useRef<HTMLButtonElement>(null);
  const prefix = demo ? "#demo/" : "#app/";
  const mail = isMail(page) || (!demo && (page==="sms" || page==="calls"));
  const close = () => showMenu(false);
  useEffect(() => {
    close();
    content.current?.scrollTo(0, 0);
  }, [page]);
  useEffect(() => {
    if (!mobile) return;
    const btn = menuToggle.current;
    side.current?.querySelector<HTMLButtonElement>(".mobile-side-head button")?.focus();
    function esc(e: KeyboardEvent) {
      if (e.key === "Escape") {
        close();
        btn?.focus();
      }
    }
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [mobile]);
  const products: Item[] = [["scan", "ChartNoAxesCombined"]];
  if (prefs.advanced && enabled("monitor")) products.push(["watch", "UserRoundSearch"]);
  if (prefs.advanced && enabled("pay")) products.push(["pay", "CreditCard"]);
  const incoming: Item[] = [
    ["inbox", "Inbox"],
    ["mail", "Mail"],
  ];
  if (enabled("phone") || phoneLab) incoming.push(["sms", "MessageSquare"], ["calls", "Phone"]);
  function group(name: string, items: Item[]) {
    return (
      <div className="nav-group">
        {name && <h4>{name}</h4>}
        {items.map(([p, symbol]) => {
          const pending = isMail(p) && unread > 0;
          return (
            <a
              key={p}
              href={prefix + p}
              className={"side-link " + (page === p ? "active" : "")}
              aria-label={pages[p]}
              title={pages[p]}
              aria-current={page === p ? "page" : undefined}
              onClick={close}
            >
              <span>
                <Icon name={symbol} size={15} />
              </span>
              <b>{pages[p]}</b>
              {pending && <small>{unread}</small>}
            </a>
          );
        })}
      </div>
    );
  }
  function start(name: Popup) {
    close();
    popup(name);
  }
  const items: [Page | "new", SymbolName, string][] = [
    ["home", "House", "Главная"],
    ["inbox", "Inbox", "Входящие"],
    ["new", "Plus", "Создать"],
    ["cards", "Grid2X2", "Маски"],
    ["settings", "Settings", "Настройки"],
  ];
  return (
    <div
      className={"cabinet " + (prefs.compact ? "collapsed " : "") + (mobile ? "menu-open" : "")}
    >
      <header className="app-header" inert={mobile}>
        <div className="app-logo-area">
          <button
            ref={menuToggle}
            className="round small-screen"
            onClick={() => showMenu(true)}
            aria-label="Открыть меню"
            aria-expanded={mobile}
          >
            <Icon name="Menu" size={23} />
          </button>
          <Brand />
          <Tool
            name={prefs.compact ? "PanelLeftOpen" : "PanelLeftClose"}
            label={prefs.compact ? "Развернуть панель" : "Свернуть панель"}
            className="round desktop"
            onClick={() => set({ compact: !prefs.compact })}
          />
        </div>
        <label className="app-search">
          <Icon name="Search" />
          <input
            type="search"
            autoComplete="off"
            aria-label="Поиск по маскам и письмам"
            id="search"
            placeholder={mail ? "Поиск по сообщениям" : "Поиск по маскам"}
            value={query}
            onChange={(e) => search(e.target.value)}
            maxLength={320}
            onKeyDown={(e) => {
              if (e.key === "Escape") search("");
            }}
          />
          <button
            onClick={() => popup("search")}
            aria-label="Искать по кабинету"
            title="Поиск по кабинету · Ctrl+K"
          >
            <kbd>/</kbd>
          </button>
        </label>
        <div className="app-account row">
          <div className="advanced">
            <Icon name="Zap" size={14} />
            <span>Все функции</span>
            <Switch
              value={prefs.advanced}
              label="Все функции"
              toggle={() => set({ advanced: !prefs.advanced })}
            />
          </div>
          {demo ? (
            <a href="#login" className="to-site demo-sign">
              Демо · Войти
            </a>
          ) : (
            <a href="#site" className="to-site">
              На сайт <Icon name="ArrowUpRight" size={14} />
            </a>
          )}
          <button
            className={"avatar " + (demo ? "demo-avatar" : "")}
            onClick={() => popup("account")}
            title="Профиль и настройки"
            aria-label={demo ? "Демо-профиль" : "Профиль и настройки"}
          >
            <Icon name="UserRound" size={17} />
          </button>
        </div>
      </header>
      <div className="app-layout">
        <div className="side-shade" onClick={close} />
        <aside ref={side} className="aside" aria-label="Кабинет">
          <div className="mobile-side-head">
            <Brand />
            <Tool name="X" label="Закрыть меню" onClick={close} />
          </div>
          <div className="nav-scroll">
            {group("", [["home", "House"]])}
            {group("Продукты", products)}
            {group("Маски", [
              ["cards", "Grid2X2"],
              ["fav", "Bookmark"],
              ["ignored", "UserRoundX"],
              ["trash", "Trash2"],
            ])}
            {group("Входящие", incoming)}
            <div className="mobile-side-links">
              <a href={prefix + "settings"} onClick={close}>
                Настройки
              </a>
              <a href="#site">На сайт</a>
            </div>
          </div>
          <div className="side-bottom">
            <button
              className="app-btn dark"
              aria-label="Новая маска"
              onClick={() => start("new")}
            >
              <Icon name="Plus" size={17} />
              <span>Новая маска</span>
            </button>
            <button className="app-btn" aria-label="Написать" onClick={() => start("compose")}>
              <Icon name="SquarePen" size={17} />
              <span>Написать</span>
            </button>
          </div>
        </aside>
        <main
          ref={content}
          className={"app-content " + (mail ? "mailroom" : "")}
          id="content"
          inert={mobile}
        >
          {children}
        </main>
      </div>
      <nav className="phone-nav" aria-label="Быстрые действия" inert={mobile}>
        {items.map(([key, sym, label]) =>
          key === "new" ? (
            <Tool
              key={key}
              name="Plus"
              label="Создать маску"
              onClick={() => start("new")}
              className="round dark"
              size={22}
            />
          ) : (
            <a
              key={key}
              href={prefix + key}
              className={
                page === key ||
                (key === "settings" && isSettings(page)) ||
                (key === "inbox" && mail)
                  ? "active"
                  : ""
              }
            >
              <Icon name={sym} size={20} />
              {label}
            </a>
          ),
        )}
      </nav>
    </div>
  );
}
