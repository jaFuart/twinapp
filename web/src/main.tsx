import { createRoot } from "react-dom/client";
import { createPortal } from "react-dom";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { lockVault } from "./vault-access";
import {
  api,
  ApiError,
  setCsrf,
  fetchSpace,
  localSpace,
  demoSpace,
  demoSession,
  mergeMessagePages,
  normalizeMessage,
  type Identity,
  type Space,
  type Message,
} from "./data";
import { Modal } from "./ui";
import { ContactDetails, CreateContact, type Actions } from "./detail";
import { Settings, Plans, PendingDeletion } from "./settings";
import { Admin } from "./admin";
import { ExtensionConnect } from "./extension";
import { SharedContactPage } from "./sharing";
import { ChromeImport } from "./chrome-import";
import { Site } from "./iris/site";
import { features } from "./iris/content";
import { Appearance, useDesign } from "./iris/appearance";
import { Cards, useOrganizer } from "./iris/cards";
import { Mailbox, Compose, type MailSelection } from "./iris/mail";
import { Renewals } from "./iris/renewals";
import { Parking, ParkingGuest } from "./iris/parking";
import { PasswordMonitor } from "./iris/security";
import { Overview, Preview } from "./iris/overview";
import { Cabinet } from "./iris/cabinet";
import { SignIn, Profile, Info, Find } from "./iris/dialogs";
import { Icon, draftSite } from "./iris/parts";
import {
  isCards,
  isMail,
  isSettings,
  isPopup,
  pages,
  initialView,
  parseView,
  offline,
  type View,
  type Page,
  type Popup,
  type Overlay,
} from "./iris/navigation";
import "./iris/base.css";
import "./iris/site.css";
import "./iris/cabinet.css";
import "./iris/overlays.css";
import "./style.css";
import "./iris/integration.css";
import "./iris/workspace.css";
import "./iris/twin.css";
import "./pult/workspace.css";
import "./pult/pult.css";
import "./iris/parking.css";

type Session = {
  id: string;
  email: string;
  status?: string;
  csrf_token: string;
  mfa_enabled: boolean;
  features?: { phone_lab?: boolean; private_vault?: boolean };
};
const errorMessage = (e: unknown) =>
  e instanceof Error ? e.message : "Не удалось завершить действие.";
const request = new URLSearchParams(location.search);
const isTokenAction = (v: View) =>
  v.kind === "auth" && (v.mode === "forwarding" || v.mode === "email-change");
const needsSession = (v: View) =>
  !offline &&
  (v.kind === "app" ||
    isTokenAction(v) ||
    (v.kind === "auth" && (v.mode === "login" || v.mode === "register")));
function Toast({ text }: { text: string }) {
  const [target, setTarget] = useState<Element>(document.body);
  useLayoutEffect(() => {
    setTarget(Array.from(document.querySelectorAll("dialog[open]")).at(-1) || document.body);
  });
  return createPortal(
    <div role="status" id="toast" className="show">
      <Icon name="Check" size={16} />
      {text}
    </div>,
    target,
  );
}
function Dashboard() {
  const [view, setView] = useState<View>(initialView);
  const [overlay, show] = useState<Overlay | null>(null);
  const [account, setAccount] = useState<Space | null>(null);
  const [pending, setPending] = useState<{ deadline?: number; mfa: boolean } | null>(null);
  const [sandbox, setDemo] = useState(localSpace);
  const [demoSite, setDemoSite] = useState(0);
  const [checking, wait] = useState(() => needsSession(view));
  const [failed, fail] = useState("");
  const [msg, notify] = useState("");
  const [query, filter] = useState("");
  const [copied, manual] = useState("");
  const [selection, selectMail] = useState<MailSelection>({});
  const [moreBusy, markMore] = useState(false);
  const [draft, setDraft] = useState("");
  const [after, setAfter] = useState<"new" | "import" | null>(null);
  const alias = useRef(
    request.get("contact") === "login"
      ? new URLSearchParams(location.hash.slice(1)).get("alias")
      : null,
  );
  const conversation = useRef(request.get("conversation"));
  const epoch = useRef(0);
  const design = useDesign();
  const page = view.kind === "app" || view.kind === "demo" ? view.page : "cards";
  const inCabinet = view.kind === "app" || view.kind === "demo";
  const demo = view.kind === "demo" || offline;
  const space = demo || !account ? sandbox : account;
  const site = view.kind === "site";
  const organizer = useOrganizer(site ? sandbox : space, site || demo || !account, reload, notify);
  const signInRequired = !offline && !account && (view.kind === "app" || isTokenAction(view));
  const active = inCabinet && !signInRequired;
  const path = site ? view.path : "";
  const signIn = view.kind === "auth" || signInRequired;
  const close = () => {
    show(null);
    manual("");
  };
  function clearSession() {
    epoch.current++;
    lockVault();
    setCsrf("");
    setAccount(null);
    setPending(null);
    selectMail({});
    filter("");
    setDraft("");
    setAfter(null);
    close();
  }
  function transition(next: View, hash: string, replace = false) {
    if (location.hash !== "#" + hash || location.search)
      history[replace ? "replaceState" : "pushState"](null, "", location.pathname + "#" + hash);
    close();
    if (view.kind === "app" && next.kind !== "app") lockVault();
    selectMail({});
    filter("");
    if (needsSession(next) && !needsSession(view)) wait(true);
    setView(next);
    setAfter(null);
    setDraft("");
    alias.current = null;
    conversation.current = null;
  }
  function go(p: Page, replace = false, kind: "app" | "demo" = demo ? "demo" : "app") {
    transition({ kind, page: p }, kind + "/" + p, replace);
  }
  function restartDemo() {
    if (!demo || !inCabinet) return;
    organizer.resetDemo();
    setDemo(demoSpace());
    setDemoSite(0);
    go("home", true, "demo");
    notify("Демо начато заново");
  }
  function login() {
    if (offline) {
      show({ kind: "about" });
      return;
    }
    transition({ kind: "auth", mode: "login" }, "login");
  }
  function begin(kind: "new" | "import", value = "") {
    const supplied = draftSite(value);
    const website = supplied.site || supplied.label;
    if (demo && inCabinet) {
      setDraft(website);
      show({ kind });
      return;
    }
    if (!inCabinet) go("cards");
    setDraft(website);
    if (!account && !offline) {
      setAfter(kind);
      return;
    }
    show({ kind });
  }
  function popup(name: Popup) {
    if (name === "design" && !active) return;
    if (name === "new" || name === "import") begin(name);
    else if (["search", "compose", "account"].includes(name) && !active) go("cards");
    else show({ kind: name });
  }
  function navigate() {
    const hash = location.hash.slice(1);
    if (isPopup(hash)) {
      popup(hash);
      return;
    }
    transition(parseView(), hash || "site", true);
  }
  function pendingDeletion(deadline: number | undefined, mfa: boolean) {
    epoch.current++;
    lockVault();
    close();
    setAccount(null);
    selectMail({});
    filter("");
    fail("");
    setPending({ deadline, mfa });
  }
  async function loadAccount() {
    const ticket = ++epoch.current;
    const me = await api<Session>("/me");
    if (ticket !== epoch.current) return null;
    if (me.status === "deletion_pending") {
      setCsrf(me.csrf_token);
      pendingDeletion(undefined, me.mfa_enabled);
      return null;
    }
    const next = await fetchSpace(me);
    if (ticket !== epoch.current) return null;
    if (account?.userId && account.userId !== next.userId) {
      lockVault();
      close();
      selectMail({});
      filter("");
    }
    setCsrf(me.csrf_token);
    setPending(null);
    setAccount((previous) => mergeMessagePages(next, previous));
    fail("");
    return next;
  }
  async function reload() {
    if (demo) return;
    try {
      await loadAccount();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        clearSession();
        notify("Сессия истекла. Войдите снова.");
      }
      throw e;
    }
  }
  async function logout() {
    lockVault();
    await api("/auth/logout", "POST");
    clearSession();
    transition({ kind: "site", path: "site" }, "site", true);
    notify("Вы вышли из аккаунта");
  }
  async function finishLink(next: Space) {
    if (alias.current) {
      const contact = next.identities.find((c) => c.email_alias.address === alias.current);
      go("cards", true, "app");
      if (contact) show({ kind: "contact", id: contact.id, panel: "vault" });
      else notify("Этот адрес не найден в вашем кабинете.");
      return;
    }
    if (conversation.current) {
      const id = conversation.current;
      go("inbox", true, "app");
      const ticket = epoch.current;
      try {
        const r = await api<{ items: Message[] }>(
          "/conversations/" + encodeURIComponent(id) + "/messages",
        );
        if (ticket !== epoch.current) return;
        const messages = r.items.map(normalizeMessage);
        const first = messages.find((x) => x.direction === "inbound") || messages[0];
        if (!first) {
          notify("В переписке пока нет писем.");
          return;
        }
        if (!first.read) {
          await api("/messages/" + first.id + "/read", "POST");
          first.read = true;
        }
        if (ticket !== epoch.current) return;
        setAccount(
          (s) =>
            s && {
              ...s,
              messages: [
                ...messages,
                ...s.messages.filter((x) => !messages.some((y) => x.id === y.id)),
              ].sort((a, b) => b.created_at - a.created_at),
            },
        );
        selectMail({ id: first.id });
      } catch (e) {
        notify(errorMessage(e));
      }
    }
  }
  async function start() {
    if (offline) return;
    wait(true);
    fail("");
    try {
      const next = await loadAccount();
      if (next) {
        if (view.kind === "auth" && (view.mode === "login" || view.mode === "register"))
          go("cards", true, "app");
        else await finishLink(next);
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        lockVault();
        close();
        setAccount(null);
        setPending(null);
        setCsrf("");
      } else {
        lockVault();
        close();
        setAccount(null);
        fail(errorMessage(e));
      }
    } finally {
      wait(false);
    }
  }
  async function loggedIn() {
    const next = await loadAccount();
    if (!next) return;
    if (alias.current || conversation.current) {
      await finishLink(next);
      return;
    }
    if (isTokenAction(view)) return;
    const follow = after;
    const initial = draft;
    go(view.kind === "app" ? view.page : "cards", true, "app");
    if (follow) {
      setDraft(initial);
      show({ kind: follow });
    }
    notify("Вы вошли в кабинет");
  }
  const navRef = useRef(navigate);
  navRef.current = navigate;
  useEffect(() => {
    if ((view.kind === "auth" && view.token) || alias.current || conversation.current)
      history.replaceState(null, "", location.pathname);
    const handle = () => navRef.current();
    window.addEventListener("hashchange", handle);
    const hash = location.hash.slice(1);
    if (isPopup(hash) && !["new", "import"].includes(hash)) {
      history.replaceState(null, "", location.pathname + "#site");
      popup(hash);
    }
    return () => window.removeEventListener("hashchange", handle);
  }, []);
  const privateRoute = needsSession(view);
  useEffect(() => {
    if (privateRoute) void start();
    else wait(false);
  }, [privateRoute]);
  useEffect(() => {
    if (checking) return;
    const hash = location.hash.slice(1);
    if (hash === "new" || hash === "import") begin(hash);
    else if (after && account) {
      show({ kind: after });
      setAfter(null);
    }
  }, [checking, account, after]);
  useEffect(() => {
    try {
      sessionStorage.setItem(demoSession, JSON.stringify(sandbox));
    } catch {
      /* Optional demo persistence. */
    }
  }, [sandbox]);
  useEffect(() => {
    if (!msg) return;
    const id = setTimeout(() => notify(""), 3400);
    return () => clearTimeout(id);
  }, [msg]);
  useLayoutEffect(() => {
    const feature = features.find((f) => path === "feature/" + f.key);
    const mode = site
      ? feature
        ? "feature"
        : path === "plans"
          ? "plans"
          : "site"
      : signIn
        ? "login"
        : "app";
    document.body.dataset.mode = mode;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", site ? "#ffce36" : "#fbfaf8");
    document.title =
      (site
        ? feature?.title || (path === "plans" ? "Тарифы" : "Все аккаунты. Один пульт.")
        : signIn
          ? "Доступ к аккаунту"
          : pages[page]) + (offline ? " — Твин · Демо" : " — Твин");
    window.scrollTo(0, 0);
    if (["gallery", "help", "stories", "steps"].includes(path))
      document.getElementById(path)?.scrollIntoView();
  }, [view, signIn]);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.defaultPrevented ||
        e.isComposing ||
        e.altKey ||
        overlay ||
        document.querySelector("dialog[open]") ||
        (e.target instanceof Element &&
          e.target.closest("input,textarea,select,[contenteditable=true]"))
      )
        return;
      if (
        (e.key === "/" || (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) &&
        active
      ) {
        e.preventDefault();
        if (e.key === "/" && (isCards(page) || isMail(page)))
          document.getElementById("search")?.focus();
        else popup("search");
      }
      if (active && !e.ctrlKey && !e.metaKey && e.key.toLowerCase() === "d") popup("design");
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [active, overlay, page, signIn]);
  useEffect(() => {
    if (!account || !active || demo || overlay || moreBusy) return;
    const id = setInterval(() => {
      if (!document.hidden && !document.querySelector("dialog[open]")) reload().catch(() => {});
    }, 45000);
    return () => clearInterval(id);
  }, [account, demo, active, overlay, moreBusy]);

  useEffect(()=>{
    function refreshed(){ if(account && !demo) reload().catch(()=>{}); }
    window.addEventListener("twin-private-upgrade",refreshed);
    return ()=>window.removeEventListener("twin-private-upgrade",refreshed);
  },[account,demo]);

  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      notify("Адрес скопирован");
    } catch {
      manual(value);
      show({ kind: "copy" });
    }
  }
  async function more() {
    if (!space.nextCursor || moreBusy || demo) return;
    const ticket = epoch.current;
    markMore(true);
    try {
      const r = await api<{ items: Message[]; next_cursor: string | null }>(
        "/messages?limit=50&cursor=" + encodeURIComponent(space.nextCursor),
      );
      if (ticket !== epoch.current) return;
      setAccount(
        (s) =>
          s && {
            ...s,
            nextCursor: r.next_cursor,
            messages: [
              ...s.messages,
              ...r.items
                .map(normalizeMessage)
                .filter((x) => !s.messages.some((y) => x.id === y.id)),
            ],
          },
      );
    } catch (e) {
      notify(errorMessage(e));
    } finally {
      markMore(false);
    }
  }
  async function letter(m?: Message, reply = false) {
    if (!m) {
      selectMail({});
      return;
    }
    const ticket = epoch.current;
    if (!m.read && !m.channel) {
      if (!demo) {
        try {
          await api("/messages/" + m.id + "/read", "POST");
        } catch (e) {
          notify(errorMessage(e));
          return;
        }
        if (ticket !== epoch.current) return;
      }
      const mark = (s: Space) => ({
        ...s,
        messages: s.messages.map((x) => (m.id === x.id ? { ...x, read: true } : x)),
      });
      if (demo) setDemo(mark);
      else setAccount((s) => s && mark(s));
    }
    if ((!isMail(page) && !(m.channel && ["sms","calls"].includes(page))) || !active) go("inbox");
    close();
    selectMail({ id: m.id, reply });
  }
  function search(value: string) {
    if (!isCards(page) && !isMail(page) && !["sms","calls"].includes(page)) go("cards");
    filter(value);
    selectMail({});
  }
  const pick = (c: Identity) => show({ kind: "contact", id: c.id });
  const openSite = (c: Identity) =>
    show({ kind: "contact", id: c.id, panel: demo ? "vault" : "mail" });
  function replaceMessage(message:Message) {
    setAccount(current=>current && current.userId===space.userId ?
      {...current,messages:current.messages.map(m=>m.id===message.id?message:m)} : current);
  }
  const a: Actions = { space, demo: demo || !account, setDemo, reload, notify, close, replaceMessage };
  const selected = space.identities.find((c) => c.id === overlay?.id);
  const unread = space.messages.filter((m) => m.direction === "inbound" && !m.read && !["quarantine", "request"].includes(m.state)).length;
  const needCheck = checking && privateRoute;
  const unavailable = !!failed && signInRequired;
  const siteKey = path.startsWith("feature/") || path === "plans" ? path : "home";
  // Only demo routes can open the fictional records used on the landing page.
  useEffect(() => {
    if (view.kind !== "demo") return;
    const target = location.hash.split("/")[2] || "";
    const card = /^(vault|mail)-([0-9]+)$/.exec(target);
    if (view.page === "cards" && card) {
      const entry = sandbox.identities.find(c => c.id === "c" + card[2]);
      if (entry) show({kind: "contact", id: entry.id, panel: card[1] === "vault" ? "vault" : "mail"});
    } else if (view.page === "inbox" && /^intro-[0-9]+$/.test(target)) {
      const message = sandbox.messages.find(m => m.id === "intro" + target.slice(6));
      if (message) void letter(message);
    }
  }, [view]);
  function content() {
    if (needCheck || unavailable)
      return (
        <main className="loading-view">
          <div role="status">
            {needCheck ? (
              "Открываем кабинет…"
            ) : (
              <>
                <h1>Кабинет временно недоступен</h1>
                <p>{failed}</p>
                <button className="app-btn dark" onClick={start}>
                  Повторить
                </button>{" "}
                <a className="app-btn" href="#site">
                  На сайт
                </a>
              </>
            )}
          </div>
        </main>
      );
    if (pending && privateRoute)
      return (
        <PendingDeletion
          {...pending}
          logout={logout}
          restored={async () => {
            const next = await loadAccount();
            if (next) {
              go("data", true, "app");
              notify("Удаление отменено");
            }
          }}
        />
      );
    if (view.kind === "site")
      return (
        <Site
          key={siteKey}
          page={path}
          account={!!account}
          design={design}
          create={(site) => begin("new", site)}
          accountDemo={{
            space: sandbox,
            update: setDemo,
            current: demoSite,
            select: setDemoSite,
            inTrash: entry => organizer.get(entry).folder === "trash",
          }}
        />
      );
    if (signIn) {
      const auth = view.kind === "auth" && !signInRequired ? view : null;
      return (
        <SignIn
          key={auth?.mode || "login"}
          mode={auth?.mode || "login"}
          token={auth?.token}
          login={loggedIn}
          account={!!account}
          continueWith={
            after === "new"
              ? "После входа вы сможете создать маску для сайта."
              : after === "import"
                ? "Войдите для переноса логинов и паролей."
                : undefined
          }
        />
      );
    }
    return (
      <Cabinet
        key={demo ? "demo" : space.userId}
        page={page}
        demo={demo}
        design={design}
        query={query}
        search={search}
        popup={popup}
        unread={unread}
        quota={space.quota}
        plan={space.subscription.name}
        email={space.email}
        phoneLab={space.phoneLab}
      >
        {isCards(page) ? (
          <Cards
            space={space}
            demo={demo}
            page={page}
            query={query}
            reset={() => filter("")}
            open={openSite}
            copy={copy}
            create={() => begin("new")}
            importCsv={() => begin("import")}
            design={design}
            organizer={organizer}
          />
        ) : page === "parking" && !demo ? (
          <Parking key={account?.userId} />
        ) : page === "watch" && !demo ? (
          <PasswordMonitor space={space} openCard={c=>show({kind:"contact",id:c.id,panel:"vault"})}/>
        ) : page === "pay" ? (
          <Renewals actions={a}/>
        ) : isMail(page) || (!demo && (page==="sms" || page==="calls")) ? (
          <Mailbox
            key={location.hash}
            actions={a}
            page={page}
            query={query}
            reset={() => filter("")}
            openCard={pick}
            select={letter}
            selection={selection}
            more={more}
            moreBusy={moreBusy}
            compose={() => popup("compose")}
          />
        ) : isSettings(page) ? (
          <Settings
            {...a}
            key={page}
            pending={pendingDeletion}
            page={page}
            login={login}
            logout={logout}
            design={design}
            go={go}
            importCsv={() => begin("import")}
            designPanel={() => popup("design")}
          />
        ) : page === "plans" ? (
          <div className="inside">
            <h1>Тариф и лимиты</h1>
            <p className="lead">
              Использовано {space.quota.used} из {space.quota.limit} адресов.
            </p>
            <Plans {...a} login={login} />
          </div>
        ) : page === "scan" || page === "home" ? (
          <Overview
            organizer={organizer}
            assessment={page === "scan"}
            copy={copy}
            masked={design.prefs.mask}
            space={space}
            demo={demo}
            openCard={openSite}
            openLetter={letter}
            create={() => begin("new")}
          />
        ) : (
          <Preview
            key={page}
            page={page}
            space={space}
            demo={demo}
            phone={(id) => show({ kind: "contact", id, panel: "phone" })}
          />
        )}
      </Cabinet>
    );
  }
  function modal() {
    if (!overlay) return null;
    switch (overlay.kind) {
      case "design":
        return <Appearance design={design} close={close} />;
      case "privacy":
      case "about":
      case "platforms":
      case "guide":
      case "extension":
      case "sample":
        return <Info kind={overlay.kind} a={a} />;
    }
    if (!active || needCheck) return null;
    switch (overlay.kind) {
      case "account":
        return <Profile a={a} logout={logout} restartDemo={restartDemo} />;
      case "compose":
        return <Compose actions={a} select={letter} />;
      case "search":
        return (
          <Find
            organizer={organizer}
            a={a}
            open={pick}
            letter={letter}
            masked={design.prefs.mask}
          />
        );
      case "copy":
        return (
          <Modal title="Скопируйте адрес" onClose={close}>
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
          </Modal>
        );
      case "new":
        return (
          <Modal title="Добавить сайт" onClose={close} key="new">
            <CreateContact
              {...a}
              initial={draft}
              created={(id, generate, addFields) => {
                filter("");
                setDraft("");
                show({ kind: "contact", id, panel: demo || generate || addFields ? "vault" : "mail", generate, addFields });
              }}
            />
          </Modal>
        );
      case "import":
        return (
          <Modal key="import" title="Импорт из Chrome" wide onClose={close}>
            {!demo ? (
              <ChromeImport onImported={reload} onClose={close} />
            ) : offline ? (
              <div className="form">
                <p>В демо уже есть примеры карточек. Импорт CSV доступен при локальном запуске с сервером.</p>
                <p>Не загружайте файлы с настоящими паролями в демонстрационные приложения.</p>
                <a className="btn primary" href="#demo/cards">Посмотреть примеры</a>
              </div>
            ) : (
              <div className="form">
                <p>
                  Войдите в личный кабинет, чтобы выбрать CSV и увидеть, какие контакты будут
                  созданы.
                </p>
                <button
                  className="btn primary"
                  onClick={() => {
                    go("cards", false, "app");
                    setAfter("import");
                  }}
                >
                  Войти в аккаунт
                </button>
              </div>
            )}
          </Modal>
        );
      case "contact":
        return (
          selected && (
            <Modal
              key={selected.id}
              className="sheet"
              title={"Карточка сайта · " + selected.label}
              onClose={close}
              custom
            >
              <ContactDetails
                {...a}
                id={selected.id}
                copy={copy}
                openLetter={letter}
                organizer={organizer}
                initialPanel={overlay.panel}
                generate={overlay.generate}
                addFields={overlay.addFields}
                openSettings={() => go("settings")}
                openMail={() => {
                  go("mail");
                  selectMail({ contact: selected.id });
                }}
              />
            </Modal>
          )
        );
    }
  }
  return (
    <div
      onClick={(e) => {
        if (
          e.defaultPrevented ||
          e.button !== 0 ||
          e.ctrlKey ||
          e.metaKey ||
          e.altKey ||
          e.shiftKey
        )
          return;
        const link = e.target instanceof Element ? e.target.closest("a") : null;
        const href = link?.getAttribute("href");
        if (!href?.startsWith("#")) return;
        const target = href.slice(1);
        if (isPopup(target)) {
          e.preventDefault();
          popup(target);
        } else if (location.hash === href) {
          e.preventDefault();
          navigate();
        }
      }}
    >
      {content()}
      {modal()}
      {msg && <Toast text={msg} />}
    </div>
  );
}
const isParking = location.pathname.replace(/\/$/, "") === "/park";
createRoot(document.getElementById("root")!).render(
  offline ? (
    <Dashboard />
  ) : isParking ? (
    <ParkingGuest />
  ) : location.pathname.replace(/\/$/, "") === "/admin" ? (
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
  !isParking &&
  !offline &&
  import.meta.env.PROD
)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
