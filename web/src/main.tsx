import { lockVault } from "./vault-access";
import { createRoot } from "react-dom/client";
import { useEffect, useState, useRef, type ReactNode } from "react";
import {
  LayoutDashboard,
  ContactRound,
  Inbox,
  SlidersHorizontal,
  CreditCard,
  BookOpen,
  Plus,
  ChevronRight,
  Menu,
  X,
  PanelLeft,
  Search,
  ShieldCheck,
  LogIn,
  AtSign,
  Mail,
  ArrowUpRight,
  Layers3,
  ChevronDown,
  Check,
  UserRound,
  RotateCw,
  FileUp,
} from "lucide-react";
import {
  api,
  ApiError,
  setCsrf,
  normalizeMessage,
  fetchSpace,
  localSpace,
  type Identity,
  type Message,
  type Space,
} from "./data";
import {
  Logo,
  ContactCard,
  MessageList,
  SectionTitle,
  Empty,
  Modal,
  Guide,
} from "./ui";
import { AuthView, type AuthMode } from "./auth-view";
import { ContactDetails, CreateContact, Letter, type Actions } from "./detail";
import { Settings, Plans } from "./settings";
import { Admin } from "./admin";
import { ExtensionConnect } from "./extension";
import { SharedContactPage } from "./sharing";
import { ChromeImport } from "./chrome-import";
import "./style.css";

const pages = {
  overview: {
    name: "Обзор",
    description: "Контакты, письма и настройки вашей приватности.",
  },
  contacts: {
    name: "Мои контакты",
    description: "Адреса, данные для входа и настройки каждого сервиса.",
  },
  inbox: {
    name: "Входящие",
    description: "Вся переписка с ваших защищённых адресов.",
  },
  plans: {
    name: "Тариф и лимиты",
    description: "Условия почтовых тарифов пилота.",
  },
  settings: {
    name: "Настройки",
    description: "Пересылка почты, доступ к аккаунту и ваши данные.",
  },
} as const;
type Page = keyof typeof pages;
type Overlay = {
  kind:
    | "create"
    | "import"
    | "guide"
    | "search"
    | "auth"
    | "contact"
    | "letter"
    | "copy"
    | "phone";
  id?: string;
  mode?: AuthMode;
  token?: string;
  panel?: "vault";
  afterLogin?: "import";
};
const hashPage = (): Page => {
  if (
    location.search.includes("InvId=") ||
    location.search.includes("invoice=")
  )
    return "plans";
  const val = location.hash.replace(/^#\/?/, "");
  return val in pages ? (val as Page) : "overview";
};
const tokenLink = () => {
  const params = new URLSearchParams(location.search),
    action = params.get("action") || "",
    token = new URLSearchParams(location.hash.slice(1)).get("token") ||
      (action === "invitation" ? "" : params.get("token")) || "";
  return token &&
    ["verify-email", "reset", "forwarding", "email-change", "invitation"].includes(action)
    ? { kind: "auth" as const, mode: action as AuthMode, token }
    : null;
};
function Dashboard() {
  const [page, setPage] = useState<Page>(hashPage),
    [overlay, setOverlay] = useState<Overlay | null>(tokenLink),
    [authTitle, setAuthTitle] = useState("Вход в Твин"),
    [mobile, showMobile] = useState(false),
    [space, setSpace] = useState<Space>(localSpace),
    [demo, isDemo] = useState(true),
    [loading, setLoading] = useState(false),
    [failed, setFailed] = useState(""),
    [msg, notify] = useState(""),
    [search, setSearch] = useState(""),
    [listQuery, setListQuery] = useState(""),
    [stateFilter, setStateFilter] = useState("all"),
    [mailFilter, setMailFilter] = useState("all"),
    [contactFilter, setContactFilter] = useState("all"),
    [timeFilter, setTimeFilter] = useState("all"),
    [copied, setCopied] = useState(""),
    [demoHelp, helpDemo] = useState(false),
    [moreBusy, setMoreBusy] = useState(false);
  const knownUser = useRef(false);
  const currentFetch = useRef(0);
  const firstLink = useRef(tokenLink());
  const requestedAlias = useRef(
    new URLSearchParams(location.search).get("contact") === "login"
      ? new URLSearchParams(location.hash.slice(1)).get("alias")
      : null,
  );
  const conversation = useRef(
    new URLSearchParams(location.search).get("conversation"),
  );
  const [pendingTag, setPendingTag] = useState("");
  function go(p: Page) {
    setPage(p);
    showMobile(false);
    setOverlay(null);
    setSearch("");
    helpDemo(false);
    if (location.hash !== "#/" + p) location.hash = "/" + p;
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function close() {
    setOverlay(null);
    setSearch("");
    setCopied("");
    helpDemo(false);
    if (firstLink.current) {
      firstLink.current = null;
      history.replaceState(null, "", location.pathname + "#/" + page);
    }
  }
  const login = () => {
    helpDemo(false);
    setAuthTitle("Вход в Твин");
    setOverlay({ kind: "auth", mode: "login" });
  };
  async function loadAccount() {
    const ticket = ++currentFetch.current;
    const me = await api<{ email: string; csrf_token: string }>("/me");
    knownUser.current = true;
    setCsrf(me.csrf_token);
    const s = await fetchSpace(me);
    if (ticket !== currentFetch.current) return;
    setSpace(s);
    isDemo(false);
    setFailed("");
    if (requestedAlias.current) {
      const target = s.identities.find(
        (item) => item.email_alias.address === requestedAlias.current,
      );
      requestedAlias.current = null;
      history.replaceState(null, "", location.pathname + "#/contacts");
      setPage("contacts");
      setOverlay(
        target ? { kind: "contact", id: target.id, panel: "vault" } : null,
      );
      if (!target) notify("Этот адрес не найден в вашем кабинете.");
    }
  }
  async function reload() {
    try {
      await loadAccount();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        lockVault();
        knownUser.current = false;
        setCsrf("");
        setSpace(localSpace());
        isDemo(true);
        setOverlay({ kind: "auth", mode: "login" });
        notify("Сессия истекла. Войдите снова.");
      }
      throw e;
    }
  }
  async function logout() {
    lockVault();
    await api("/auth/logout", "POST");
    currentFetch.current++;
    knownUser.current = false;
    setCsrf("");
    isDemo(true);
    setSpace(localSpace());
    go("overview");
    notify("Вы вышли из аккаунта");
  }
  async function openConversation() {
    const id = conversation.current;
    if (!id) return;
    conversation.current = null;
    const r = await api<{ items: Message[] }>(
      "/conversations/" + encodeURIComponent(id) + "/messages",
    );
    const messages = r.items.map(normalizeMessage);
    const letter =
      messages.find((x) => x.direction === "inbound") || messages[0];
    if (!letter) return;
    setSpace((s) => ({
      ...s,
      messages: [
        ...messages,
        ...s.messages.filter((x) => !messages.some((y) => y.id === x.id)),
      ],
    }));
    setPage("inbox");
    setOverlay({ kind: "letter", id: letter.id });
    history.replaceState(null, "", location.pathname + "#/inbox");
    if (!letter.read) {
      await api("/messages/" + letter.id + "/read", "POST");
      setSpace((s) => ({
        ...s,
        messages: s.messages.map((x) =>
          x.id === letter.id ? { ...x, read: true } : x,
        ),
      }));
    }
  }
  async function more() {
    if (!space.nextCursor || moreBusy) return;
    setMoreBusy(true);
    try {
      const r = await api<{ items: Message[]; next_cursor: string | null }>(
        "/messages?limit=50&cursor=" + encodeURIComponent(space.nextCursor),
      );
      setSpace((s) => ({
        ...s,
        nextCursor: r.next_cursor,
        messages: [
          ...s.messages,
          ...r.items
            .map(normalizeMessage)
            .filter((x) => !s.messages.some((y) => y.id === x.id)),
        ],
      }));
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setMoreBusy(false);
    }
  }
  async function start() {
    if (
      location.protocol === "file:" ||
      document.documentElement.dataset.preview === "demo"
    )
      return;
    setLoading(true);
    try {
      await loadAccount();
      if (conversation.current)
        await openConversation().catch((e) => notify(e.message));
    } catch (e) {
      if (
        e instanceof ApiError &&
        e.status === 401 &&
        ((!firstLink.current && location.origin === "https://twinapp.ru") ||
          conversation.current ||
          requestedAlias.current ||
          ["email-change", "forwarding"].includes(
            firstLink.current?.mode || "",
          ))
      )
        login();
      if (knownUser.current) setFailed((e as Error).message);
      else if (!(e instanceof ApiError && e.status === 401))
        setPendingTag("Сервер недоступен. Открыто демопространство.");
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    if (firstLink.current?.mode === "invitation") {
      history.replaceState(null, "", location.pathname);
    }
    start();
    const onHash = () => {
      if (!location.hash.startsWith("#/")) return;
      setPage(hashPage());
      setOverlay(null);
      showMobile(false);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    if (!demo) return;
    try {
      sessionStorage.setItem("ukrytie.demo.v1", JSON.stringify(space));
    } catch {
      /* Storage is optional. */
    }
  }, [space, demo]);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => notify(""), 3400);
    return () => clearTimeout(t);
  }, [msg]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (
        (e.key === "/" ||
          (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) &&
        !overlay &&
        !(
          e.target instanceof Element &&
          e.target.closest("input,textarea,select")
        )
      ) {
        e.preventDefault();
        setSearch("");
        setOverlay({ kind: "search" });
      }
      if (e.key === "Escape") {
        showMobile(false);
        helpDemo(false);
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [overlay]);
  useEffect(() => {
    if (demo || overlay || document.visibilityState === "hidden") return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") reload().catch(() => {});
    }, 45000);
    return () => clearInterval(id);
  }, [demo, overlay]);
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      notify("Адрес скопирован");
    } catch {
      setCopied(value);
      setOverlay({ kind: "copy" });
    }
  }
  async function openLetter(m: Message) {
    if (!m.read) {
      if (demo)
        setSpace((s) => ({
          ...s,
          messages: s.messages.map((x) =>
            x.id === m.id ? { ...x, read: true } : x,
          ),
        }));
      else
        try {
          await api("/messages/" + m.id + "/read", "POST");
          setSpace((s) => ({
            ...s,
            messages: s.messages.map((x) =>
              x.id === m.id ? { ...x, read: true } : x,
            ),
          }));
        } catch (e) {
          notify((e as Error).message);
          return;
        }
    }
    setOverlay({ kind: "letter", id: m.id });
  }
  const pick = (c: Identity) => setOverlay({ kind: "contact", id: c.id });
  const unread = space.messages.filter(
    (x) => !x.read && x.direction !== "outbound",
  ).length;
  const incoming = space.messages.filter((x) => x.direction !== "outbound");
  const a: Actions = { space, demo, setDemo: setSpace, reload, notify, close };
  const nav = (p: Page, icon: ReactNode, counter = false) => (
    <button
      className={"nav-link " + (page === p ? "selected" : "")}
      onClick={() => {
        setListQuery("");
        setContactFilter("all");
        setMailFilter("all");
        go(p);
      }}
      aria-current={page === p ? "page" : undefined}
    >
      {icon}
      <span>{pages[p].name}</span>
      {counter && unread > 0 && <b>{unread}</b>}
    </button>
  );
  const grid = (items: Identity[]) => (
    <div className="contacts-grid">
      {items.map((c) => (
        <ContactCard
          key={c.id}
          contact={c}
          onOpen={() => pick(c)}
          onCopy={() => copy(c.email_alias.address)}
        />
      ))}
    </div>
  );
  const q = listQuery.trim().toLowerCase(),
    sq = search.trim().toLowerCase();
  const match = (c: Identity, term: string) =>
    [c.label, c.site_host, c.login_origin, c.email_alias.address].some((v) =>
      v?.toLowerCase().includes(term),
    );
  const contactResults = space.identities.filter(
    (c) =>
      match(c, q) &&
      (stateFilter === "all" || c.email_alias.state === stateFilter),
  );
  const visibleMail = (
    mailFilter === "outbound"
      ? space.messages.filter((x) => x.direction === "outbound")
      : incoming
  ).filter(
    (x) =>
      (mailFilter !== "unread" || !x.read) &&
      (mailFilter !== "quarantine" || x.state.includes("quarant")) &&
      (contactFilter === "all" || x.identity_id === contactFilter) &&
      (!q || [x.subject, x.sender].some((v) => v.toLowerCase().includes(q))) &&
      (timeFilter === "all" ||
        Date.now() / 1000 - x.created_at < Number(timeFilter) * 86400),
  );
  const selectedContact = space.identities.find((x) => x.id === overlay?.id),
    selectedMail = space.messages.find((x) => x.id === overlay?.id);
  const showGuide = () => {
    setOverlay({ kind: "guide" });
    showMobile(false);
  };
  const openAction = async () => {
    if (requestedAlias.current) {
      await loadAccount();
      return;
    }
    if (conversation.current) {
      await loadAccount();
      await openConversation().catch((e) => {
        close();
        notify(e.message);
      });
      return;
    }
    if (
      firstLink.current?.mode === "forwarding" ||
      firstLink.current?.mode === "email-change"
    ) {
      await loadAccount();
      setOverlay({ ...firstLink.current });
      return;
    }
    await loadAccount();
    if (overlay?.afterLogin === "import") {
      setOverlay({ kind: "import" });
      return;
    }
    close();
    notify("Вы вошли в кабинет");
  };
  function formTitle() {
    switch (overlay?.kind) {
      case "auth":
        return authTitle;
      case "create":
        return "Новый контакт";
      case "import":
        return "Импорт из Chrome";
      case "guide":
        return "Как работает Твин";
      case "contact":
        return "Настройки контакта";
      case "letter":
        return "Письмо";
      case "copy":
        return "Скопируйте адрес";
      case "search":
        return "Поиск по кабинету";
      case "phone":
        return "Телефонные номера";
      default:
        return "";
    }
  }
  return (
    <div className="shell">
      {mobile && (
        <button
          className="scrim"
          onClick={() => showMobile(false)}
          aria-label="Закрыть меню"
        />
      )}
      <aside className={"sidebar " + (mobile ? "visible" : "")}>
        <div className="brand-row">
          <button onClick={() => go("overview")} aria-label="Твин — обзор">
            <Logo />
          </button>
          <button
            className="mobile-close"
            onClick={() => showMobile(false)}
            aria-label="Закрыть меню"
          >
            <X size={20} />
          </button>
        </div>
        <nav className="nav">
          <div className="nav-caption">Пространство</div>
          {nav("overview", <LayoutDashboard />)}
          {nav("contacts", <ContactRound />)}
          {nav("inbox", <Inbox />, true)}
          <div className="nav-divider" />
          <div className="nav-caption">Управление</div>
          {nav("settings", <SlidersHorizontal />)}
          {nav("plans", <CreditCard />)}
        </nav>
        <div className="side-bottom">
          <div className="side-plan">
            <div>
              <span className="plan-icon">
                <Layers3 size={17} />
              </span>
              <strong>Тариф {space.subscription.name}</strong>
            </div>
            <p>
              <span>Почтовые адреса</span>
              <b>
                {space.quota.used} / {space.quota.limit}
              </b>
            </p>
            <progress value={space.quota.used} max={space.quota.limit} />
            <button onClick={() => go("plans")}>
              Управлять тарифом
              <ChevronRight size={14} />
            </button>
          </div>
          <button className="side-help" onClick={showGuide}>
            <BookOpen size={18} />
            Как это работает
          </button>
          <button
            className="profile"
            onClick={demo ? login : () => go("settings")}
          >
            <span className="avatar">
              {demo ? (
                <UserRound size={18} />
              ) : (
                space.email.slice(0, 1).toUpperCase()
              )}
            </span>
            <span>
              <b>{demo ? "Демо-профиль" : space.email}</b>
              <small>{demo ? "Войти в аккаунт" : "Личный аккаунт"}</small>
            </span>
            {demo ? <LogIn size={16} /> : <ChevronRight size={16} />}
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header className="top">
          <div className="crumb">
            <button
              className="menu-btn"
              onClick={() => showMobile(true)}
              aria-label="Открыть меню"
            >
              <Menu size={21} />
            </button>
            <span className="desktop-crumb">
              <PanelLeft size={17} />
              Кабинет
            </span>
            <span className="slash">/</span>
            <span>{pages[page].name}</span>
          </div>
          <div className="top-actions">
            <button
              className="search-trigger"
              onClick={() => {
                setSearch("");
                setOverlay({ kind: "search" });
              }}
              aria-label="Искать по кабинету"
            >
              <Search size={16} />
              <span>Поиск</span>
              <kbd>/</kbd>
            </button>
            <i />
            {demo ? (
              <button
                className="demo-pill"
                onClick={() => helpDemo(!demoHelp)}
                aria-expanded={demoHelp}
              >
                <span />
                Деморежим
                <ChevronDown size={12} />
              </button>
            ) : (
              <button className="demo-pill" onClick={() => go("settings")}>
                <ShieldCheck size={14} />
                Аккаунт
              </button>
            )}
            {demoHelp && (
              <div className="demo-pop">
                <b>Демонстрационное пространство</b>
                <p>
                  {pendingTag ||
                    "Письма и адреса здесь — примеры. Изменения хранятся в этой вкладке."}
                </p>
                <button className="btn primary" onClick={login}>
                  Войти в аккаунт
                </button>
              </div>
            )}
          </div>
        </header>
        <main>
          <div className="page-heading">
            <div>
              <h1>{pages[page].name}</h1>
              <p>{pages[page].description}</p>
            </div>
            {["overview", "contacts"].includes(page) && (
              <span
                className={page === "contacts" ? "contact-page-actions" : "overview-actions"}
              >
                {page === "contacts" && (
                  <button
                    className="btn secondary"
                    onClick={() => setOverlay({ kind: "import" })}
                  >
                    <FileUp size={17} />
                    Импорт CSV
                  </button>
                )}
                <button
                  className="btn primary create-btn"
                  onClick={() => setOverlay({ kind: "create" })}
                >
                  <Plus size={18} />
                  Создать контакт
                </button>
              </span>
            )}
            {page === "inbox" && !demo && (
              <button
                className="btn secondary"
                onClick={() =>
                  reload()
                    .then(() => notify("Входящие обновлены"))
                    .catch((e) => notify(e.message))
                }
              >
                <RotateCw size={16} />
                Обновить
              </button>
            )}
          </div>
          {loading ? (
            <div className="panel" role="status">
              Открываем кабинет…
            </div>
          ) : failed ? (
            <div className="panel">
              <h2>Кабинет временно недоступен</h2>
              <p>{failed}</p>
              <button className="btn secondary" onClick={start}>
                Повторить
              </button>
            </div>
          ) : (
            <>
              {space.forwarding.inbound_paused && ["overview", "contacts", "inbox"].includes(page) && (
                <p className="notice mail-status" role="status">
                  <Mail size={16} />
                  <strong>Приём почты приостановлен.</strong>{" "}
                  Можно создавать адреса и сохранять пароли. Письма и коды с сайтов пока не приходят.
                </p>
              )}
              {page === "overview" && (
                <>
                  <section className="hero">
                    <div className="hero-copy">
                      <div className="hero-label">
                        <span className="label-line" />
                        <ShieldCheck size={14} />
                        Почтовая защита
                      </div>
                      <h2>
                        Личный email —<br />
                        только для вас.
                      </h2>
                      <p>
                        {space.forwarding.inbound_paused ? (
                          "Создавайте отдельный адрес для каждого сайта и храните пароль в той же карточке."
                        ) : (
                          <>Оставляйте сервисам отдельные адреса.
                            <br className="desktop-break" /> Вся переписка соберётся здесь.</>
                        )}
                      </p>
                      <button onClick={showGuide}>
                        Как это работает <ArrowUpRight size={15} />
                      </button>
                    </div>
                  </section>
                  <section className="dash-section">
                    <SectionTitle
                      title="Мои контакты"
                      count={space.identities.length}
                      action="Все контакты"
                      onAction={() => {
                        setStateFilter("all");
                        setListQuery("");
                        go("contacts");
                      }}
                    />
                    {space.identities.length ? (
                      grid(space.identities.slice(0, 3))
                    ) : (
                      <Empty
                        type="contacts"
                        title="Создайте первый контакт"
                        body="Он получит собственный адрес для входящих писем."
                        action={
                          <button
                            className="btn secondary"
                            onClick={() => setOverlay({ kind: "create" })}
                          >
                            Создать контакт
                          </button>
                        }
                      />
                    )}
                  </section>
                  <section className="dash-section">
                    <SectionTitle
                      title="Последние письма"
                      action="Все письма"
                      onAction={() => {
                        setMailFilter("all");
                        setContactFilter("all");
                        setListQuery("");
                        go("inbox");
                      }}
                    />
                    {incoming.length ? (
                      <MessageList
                        messages={incoming.slice(0, 3)}
                        contacts={space.identities}
                        open={openLetter}
                      />
                    ) : (
                      <Empty
                        title="Писем пока нет"
                        body="Полученные на ваши адреса письма появятся здесь."
                      />
                    )}
                  </section>
                </>
              )}
              {page === "contacts" && (
                <>
                  <div className="toolbar">
                    <label className="search-box">
                      <Search size={17} />
                      <input
                        aria-label="Поиск контактов"
                        placeholder="Название, сайт или адрес"
                        value={listQuery}
                        onChange={(e) => setListQuery(e.target.value)}
                      />
                    </label>
                    <select
                      aria-label="Состояние контакта"
                      value={stateFilter}
                      onChange={(e) => setStateFilter(e.target.value)}
                    >
                      <option value="all">Все состояния</option>
                      <option value="active">Активные</option>
                      <option value="disabled">Отключённые</option>
                    </select>
                  </div>
                  {contactResults.length ? (
                    grid(contactResults)
                  ) : (
                    <Empty
                      type="contacts"
                      title={
                        space.identities.length
                          ? "Контакты не найдены"
                          : "Здесь будут ваши контакты"
                      }
                      body={
                        space.identities.length
                          ? "Попробуйте другое название или состояние."
                          : "Создайте контакт, чтобы получить отдельный адрес."
                      }
                    />
                  )}
                  <div className="foot-meta">
                    <AtSign size={15} />
                    {space.quota.used} из {space.quota.limit} адресов по тарифу{" "}
                    {space.subscription.name}
                  </div>
                </>
              )}
              {page === "inbox" && (
                <>
                  <div className="tabs">
                    {[
                      ["all", "Все"],
                      ["unread", "Непрочитанные"],
                      ["outbound", "Ответы"],
                      ["quarantine", "Карантин"],
                    ].map(([v, t]) => (
                      <button
                        key={v}
                        className={mailFilter === v ? "active" : ""}
                        onClick={() => setMailFilter(v)}
                      >
                        {t}
                      </button>
                    ))}
                  </div>
                  <div className="toolbar">
                    <label className="search-box">
                      <Search size={17} />
                      <input
                        aria-label="Поиск писем"
                        placeholder="Тема или отправитель"
                        value={listQuery}
                        onChange={(e) => setListQuery(e.target.value)}
                      />
                    </label>
                    <select
                      aria-label="Фильтр по контакту"
                      value={contactFilter}
                      onChange={(e) => setContactFilter(e.target.value)}
                    >
                      <option value="all">Все контакты</option>
                      {space.identities.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="Период писем"
                      value={timeFilter}
                      onChange={(e) => setTimeFilter(e.target.value)}
                    >
                      <option value="all">За всё время</option>
                      <option value="1">За сутки</option>
                      <option value="7">За неделю</option>
                    </select>
                  </div>
                  {visibleMail.length ? (
                    <MessageList
                      messages={visibleMail}
                      contacts={space.identities}
                      open={openLetter}
                    />
                  ) : (
                    <Empty
                      title="Писем нет"
                      body="При выбранных условиях писем для показа нет."
                    />
                  )}
                  {space.nextCursor && (
                    <button
                      className="btn secondary load-more"
                      disabled={moreBusy}
                      onClick={more}
                    >
                      {moreBusy ? "Загружаем…" : "Загрузить ещё письма"}
                    </button>
                  )}
                </>
              )}
              {page === "plans" && <Plans {...a} login={login} />}
              {page === "settings" && (
                <Settings {...a} login={login} logout={logout} />
              )}
            </>
          )}
        </main>
      </div>
      {overlay && (
        <Modal
          title={formTitle()}
          wide={["letter", "contact", "import"].includes(overlay.kind)}
          onClose={close}
          key={
            overlay.kind + String(overlay.id || "") + String(overlay.mode || "")
          }
        >
          {overlay.kind === "auth" && (
            <AuthView
              initial={overlay.mode || "login"}
              token={overlay.token}
              onLogin={openAction}
              changeTitle={setAuthTitle}
            />
          )}
          {overlay.kind === "create" && <CreateContact {...a} />}
          {overlay.kind === "import" && demo && (
            <div className="form">
              <p>
                Войдите в личный кабинет, чтобы выбрать CSV и увидеть, какие
                контакты будут созданы.
              </p>
              {location.protocol === "file:" ? (
                <a className="btn primary" href="http://localhost:8080/#/contacts">
                  Открыть локальный кабинет
                </a>
              ) : (
                <button
                  className="btn primary"
                  onClick={() => {
                    setAuthTitle("Вход в Твин");
                    setOverlay({ kind: "auth", mode: "login", afterLogin: "import" });
                  }}
                >
                  Войти в аккаунт
                </button>
              )}
            </div>
          )}
          {overlay.kind === "import" && !demo && (
            <ChromeImport onImported={reload} onClose={close} />
          )}
          {overlay.kind === "guide" && <Guide />}
          {overlay.kind === "contact" && selectedContact && (
            <ContactDetails
              {...a}
              id={selectedContact.id}
              copy={copy}
              initialPanel={overlay.panel}
              openLogin={login}
              openSettings={() => go("settings")}
              openMail={() => {
                setContactFilter(selectedContact.id);
                setMailFilter("all");
                setListQuery("");
                go("inbox");
              }}
            />
          )}
          {overlay.kind === "letter" && selectedMail && (
            <Letter {...a} message={selectedMail} />
          )}
          {overlay.kind === "copy" && (
            <div className="form">
              <p>Выделите адрес и скопируйте его вручную.</p>
              <input
                aria-label="Адрес для копирования"
                readOnly
                value={copied}
                onFocus={(e) => e.target.select()}
                autoFocus
              />
            </div>
          )}
          {overlay.kind === "search" && (
            <div className="search-panel">
              <label className="search-box">
                <Search size={18} />
                <input
                  aria-label="Запрос для поиска"
                  autoFocus
                  placeholder="Контакт, адрес или тема письма"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
              <h3>Контакты</h3>
              {space.identities
                .filter((c) => match(c, sq))
                .slice(0, 8)
                .map((c) => (
                  <button
                    key={c.id}
                    className="search-result"
                    onClick={() => pick(c)}
                  >
                    <AtSign size={17} />
                    <span>
                      {c.label}
                      <small>{c.email_alias.address}</small>
                    </span>
                    <ChevronRight size={15} />
                  </button>
                ))}
              {!space.identities.some((c) => match(c, sq)) && (
                <p className="muted">Совпадений нет.</p>
              )}
              <h3>Письма</h3>
              {space.messages
                .filter((x) =>
                  [x.subject, x.sender].some((v) =>
                    v.toLowerCase().includes(sq),
                  ),
                )
                .slice(0, 6)
                .map((m) => (
                  <button
                    key={m.id}
                    className="search-result"
                    onClick={() => openLetter(m)}
                  >
                    <Mail size={17} />
                    <span>{m.subject || "Без темы"}</span>
                    <ChevronRight size={15} />
                  </button>
                ))}
              {!space.messages.some((x) =>
                [x.subject, x.sender].some((v) => v.toLowerCase().includes(sq)),
              ) && <p className="muted">Совпадений нет.</p>}
            </div>
          )}
        </Modal>
      )}
      {msg && (
        <div className="toast" role="status">
          <Check size={16} />
          {msg}
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  location.pathname.replace(/\/$/, "") === "/admin" ? (
    <Admin />
  ) : new URLSearchParams(location.search).get("extension") === "connect" ? (
    <ExtensionConnect />
  ) : new URLSearchParams(location.search).get("share") === "contact" ? (
    <SharedContactPage />
  ) : (
    <Dashboard />
  ),
);
if (
  "serviceWorker" in navigator &&
  location.protocol !== "file:" &&
  document.documentElement.dataset.preview !== "demo" &&
  import.meta.env.PROD
)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
