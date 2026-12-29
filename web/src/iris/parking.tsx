import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Bell, CarFront, Check, CircleCheck, Clock3, Copy, Lightbulb, LockKeyhole,
  MessageCircle, Printer, RefreshCw, ScanLine, Send, Smartphone, SquareSplitVertical,
} from "lucide-react";
import { api, ApiError } from "../data";
import { Modal } from "../ui";
import { ParkingCar } from "./parking-car";

const reasons = {
  blocked: { title: "Вы перекрыли выезд", replies: ["Выйду через 3 минуты", "Уже иду"], icon: CarFront },
  lights: { title: "У вас горят фары", replies: ["Спасибо, сейчас выключу", "Они погаснут сами"], icon: Lightbulb },
  window: { title: "Открыто окно", replies: ["Спасибо, проверю", "Я рядом, уже иду"], icon: SquareSplitVertical },
};
type Reason = keyof typeof reasons;
type Signal = { id: string; created_at: number; reason: Reason; answer: number | null; remaining: number };
type Pass = { url: string; qr: string[]; live: boolean; version: number };
type Feed = { signals: Signal[]; live: boolean; version: number };
type GuestState = { state: "sent" | "answered"; reason: Reason; answer: number | null; remaining: number }
  | { state: "closed" | "choose" | "inactive" | "loading" };
const message = (e: unknown) => e instanceof ApiError ? e.message : "Нет связи с Твином. Попробуйте ещё раз.";

// This page deliberately never uses the dashboard's cookies or session headers.
async function guestPost<T>(action: string, data: object): Promise<T> {
  const request = new AbortController();
  const timer = window.setTimeout(() => request.abort(), 9500);
  try {
    const response = await fetch("/api/v1/parking/guest/" + action, {
      method: "POST", cache: "no-store", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
      headers: { "Content-Type": "application/json" }, signal: request.signal, body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new ApiError(response.status, result.error?.message || "Не удалось отправить сигнал.");
    return result;
  } finally { window.clearTimeout(timer); }
}

function newTicket() {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function readTicket(name: string) {
  try {
    const value = sessionStorage.getItem(name);
    if (value && /^[A-Za-z0-9_-]{43}$/.test(value)) return value;
  } catch { /* Private mode may block tab storage. */ }
  return "";
}

async function sendSignal(ticket: {code: string; guest: string}, reason: Reason): Promise<GuestState> {
  try {
    return await guestPost<GuestState>("send", {...ticket, reason});
  } catch (error) {
    // A connection can drop after the server commits. Recover the original signal
    // with the same ticket even if the visitor chose another reason before retrying.
    if (error instanceof ApiError && error.status < 500 && error.status !== 409) throw error;
    const saved = await guestPost<GuestState>("status", ticket);
    if (saved.state === "closed" && !(error instanceof ApiError && error.status === 409)) throw error;
    return saved;
  }
}

export function ParkingGuest() {
  const [code, setCode] = useState(() => location.hash.slice(1));
  useEffect(() => {
    document.title = "Твин · Связаться с водителем";
    const update = () => setCode(location.hash.slice(1));
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return <GuestDialog key={code} code={code}/>;
}

function GuestDialog({code}: {code: string}) {
  const slot = "twin.parking." + code;
  const [reason, select] = useState<Reason>("blocked");
  const [view, setView] = useState<GuestState>({state: "loading"});
  const [error, fail] = useState("");
  const [busy, lock] = useState(false);
  const guest = useRef("");
  const sequence = useRef(0);
  const pending = useRef(false);

  function remember(key: string) {
    guest.current = key;
    try {
      if (key) sessionStorage.setItem(slot, key);
      else sessionStorage.removeItem(slot);
    } catch { /* The response can still arrive while this tab stays open. */ }
  }
  async function run(action: "check" | "send" | "status" | "close", quiet = false) {
    if (pending.current) return;
    if (!/^[\w-]{32}$/.test(code)) { setView({state:"inactive"}); return; }
    const turn = ++sequence.current;
    if (!quiet) {
      pending.current = true;
      lock(true);
      fail("");
    }
    try {
      if (action === "send" && !guest.current) remember(newTicket());
      const ticket = {code, guest: guest.current};
      const next: GuestState = action === "check"
        ? {state: (await guestPost<{live:boolean}>("check", {code})).live ? "choose" : "inactive"}
        : action === "send" ? await sendSignal(ticket, reason) : await guestPost<GuestState>(action, ticket);
      if (turn !== sequence.current) return;
      if (next.state === "closed") remember("");
      if ("reason" in next) select(next.reason);
      setView(next);
      fail("");
    } catch (e) {
      if (turn !== sequence.current) return;
      if (e instanceof ApiError && e.status === 404) {
        remember("");
        setView({state:"inactive"});
      } else {
        if (action === "send" && e instanceof ApiError && e.status === 429) remember("");
        fail(message(e));
      }
    } finally {
      if (!quiet && turn === sequence.current) {
        pending.current = false;
        lock(false);
      }
    }
  }
  useEffect(() => {
    guest.current = readTicket(slot);
    void run(guest.current ? "status" : "check");
    return () => { sequence.current++; pending.current = false; };
  }, [code]);
  const chatting = view.state === "sent" || view.state === "answered";
  useEffect(() => {
    if (!chatting) return;
    let active = true;
    let timer: number;
    const schedule = () => {
      timer = window.setTimeout(poll, document.hidden ? 10000 : view.state === "sent" ? 2400 : 5500);
    };
    let checking = false;
    async function poll() {
      if (checking || !active) return;
      window.clearTimeout(timer);
      checking = true;
      await run("status", true);
      checking = false;
      if (active) schedule();
    }
    function resume() { if (!document.hidden) void poll(); }
    schedule();
    document.addEventListener("visibilitychange", resume);
    return () => { active = false; window.clearTimeout(timer); document.removeEventListener("visibilitychange", resume); };
  }, [view.state]);
  const answered = view.state === "answered";
  return (
    <main className="park-guest" data-reason={view.state === "inactive" || view.state === "closed" ? "" : reason}>
      <section className="park-dialog">
        <ParkingCar />
        <div className="park-chat" aria-live="polite">
          {view.state === "choose" ? <>
            <h1>Что случилось?</h1>
            <div className="park-choices" role="group" aria-label="Причина обращения">
              {(Object.keys(reasons) as Reason[]).map(id => {
                const {title, icon: Glyph} = reasons[id];
                return <button key={id} disabled={busy} aria-pressed={reason === id}
                  onClick={() => {select(id); fail("");}}>
                  <Glyph size={20}/>{title}<i/>
                </button>;
              })}
            </div>
            <button disabled={busy} className="park-primary" onClick={() => void run("send")}>
              {busy ? "Отправляем…" : "Сообщить водителю"} <Send size={17}/>
            </button>
          </> : "reason" in view ? <>
            <h1>{answered ? "Водитель ответил" : "Сигнал отправлен"}</h1>
            <div className="park-bubble mine"><small>Вы</small>{reasons[view.reason].title}</div>
            {view.answer !== null ?
              <div className="park-bubble"><small>Водитель</small>{reasons[view.reason].replies[view.answer]}</div> :
              <p className="park-hint"><Clock3 size={21}/>Оставьте вкладку открытой, чтобы увидеть ответ. Диалог доступен 20 минут.</p>}
            <button className="park-secondary" disabled={busy} onClick={() => void run("close")}>
              {answered ? "Спасибо, всё решено" : "Отменить запрос"}
            </button>
          </> : view.state === "closed" ? <>
            <div className="park-center">
              <span className="park-orb"><CircleCheck/></span><h1>Диалог завершён</h1>
              <p>Теперь можно закрыть вкладку.</p>
            </div>
            <button className="park-secondary" disabled={busy} onClick={() => void run("check")}>Новый сигнал</button>
          </> : view.state === "inactive" ? <>
            <div className="park-center">
              <span className="park-orb"><LockKeyhole/></span><h1>Связь приостановлена</h1>
              <p>Этот QR-код отключён или заменён. Проверьте карточку под стеклом.</p>
            </div>
            <button className="park-secondary" disabled={busy} onClick={() => void run("check")}>Проверить ещё раз</button>
          </> : <div className="park-center">
            <span className="park-orb"><ScanLine/></span><h1>{error ? "Нет подключения" : "Проверяем карточку…"}</h1>
            {error && <button className="park-secondary" onClick={() => void run(guest.current ? "status" : "check")}>Повторить</button>}
          </div>}
          {error && <p role="alert" className="park-error">{error}</p>}
        </div>
        <div className="park-private"><LockKeyhole size={14}/>Номера телефонов скрыты</div>
      </section>
    </main>
  );
}

function PassGraphic({card}: {card: Pass}) {
  const size = card.qr.length;
  const path = card.qr.map((row,y) => Array.from(row.matchAll(/1+/g), match =>
    "M" + match.index + " " + y + "h" + match[0].length + "v1h-" + match[0].length + "Z").join("")).join("");
  return (
    <svg className="park-pass" viewBox="0 0 550 300" role="img" aria-label="Твин · Парковка. QR-код для связи с водителем">
      <rect width="550" height="300" fill="#6040c8" rx="26"/>
      <svg width="550" height="300" overflow="hidden">
        <g transform="rotate(32 330 150)" stroke="#fff" strokeWidth="38" fill="none" opacity=".072">
          <rect x="232" y="-120" rx="129" width="270" height="515"/>
          <rect x="330" y="-135" rx="129" width="270" height="515"/>
        </g>
      </svg>
      <g fill="#fff" fontFamily="tw-sans, Arial, sans-serif">
        <g transform="translate(30 34)" stroke="#fff" fill="none" strokeWidth="4">
          <rect width="24" height="25" rx="9" opacity=".65"/><rect x="15" width="24" height="25" rx="9"/>
        </g>
        <text x="81" y="55" fontWeight="550" fontSize="23">Твин · Парковка</text>
        <g fontFamily="tw-serif, Georgia, serif" fontSize="40" letterSpacing="-1.4">
          <text x="29" y="130">Связаться</text><text x="29" y="174">с водителем</text>
        </g>
        <text x="31" y="236" fontSize="18">Наведите камеру на QR</text>
        <text x="31" y="262" fontSize="17">{new URL(card.url).host}</text>
      </g>
      <rect x="283" y="31" width="238" height="238" rx="18" fill="#fff"/>
      <svg x="286" y="34" width="232" height="232" viewBox={"0 0 " + size + " " + size}>
        <path fill="#19152a" d={path} shapeRendering="crispEdges"/>
      </svg>
    </svg>
  );
}

export function Parking() {
  const [card, setCard] = useState<Pass | null>();
  const [entries, setEntries] = useState<Signal[]>([]);
  const [error, fail] = useState("");
  const [copy, copied] = useState(false);
  const [confirm, ask] = useState(false);
  const [busy, lock] = useState(false);
  const active = useRef(false);
  const sequence = useRef(0);
  const processing = useRef(false);
  const base = "/parking";

  async function sync() {
    if (processing.current) return;
    const current = ++sequence.current;
    try {
      const feed = await api<Feed>(base + "/signals");
      const latest = card === undefined || feed.version !== (card?.version || 0)
        ? (await api<{card: Pass | null}>(base + "/card")).card : card;
      if (!active.current || current !== sequence.current) return;
      setCard(latest);
      setEntries(latest?.live && latest.version === feed.version ? feed.signals : []);
      fail("");
    } catch (e) {
      if (!active.current || current !== sequence.current) return;
      if (e instanceof ApiError && [401,403].includes(e.status)) { setCard(undefined); setEntries([]); }
      fail(message(e));
    }
  }
  useEffect(() => {
    active.current = true;
    let timer: number;
    let fetching = false;
    let running = true;
    async function update() {
      if (fetching || !running || document.hidden) return;
      window.clearTimeout(timer);
      fetching = true;
      await sync();
      fetching = false;
      if (running) timer = window.setTimeout(update, card?.live ? 4000 : 15000);
    }
    void update();
    document.addEventListener("visibilitychange", update);
    return () => {
      active.current = false;
      sequence.current++;
      running = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [card]);
  async function change(path: string, body: object) {
    if (processing.current) return;
    processing.current = true;
    sequence.current++;
    lock(true);
    fail("");
    copied(false);
    ask(false);
    try {
      const result = await api<{card?: Pass}>(base + path, "POST", body);
      if (!active.current) return;
      if (result.card) { setCard(result.card); setEntries([]); }
      else { processing.current = false; await sync(); }
    } catch (e) {
      if (!active.current) return;
      if (e instanceof ApiError && [404,409].includes(e.status)) { processing.current = false; await sync(); }
      fail(message(e));
    } finally { processing.current = false; lock(false); }
  }
  async function copyLink() {
    if (!card) return;
    try { await navigator.clipboard.writeText(card.url); copied(true); }
    catch { fail("Не удалось скопировать ссылку. Отсканируйте QR-код камерой."); }
  }
  return (
    <div className="inside park-owner">
      <h1>Парковка</h1>
      <p className="lead">Оставьте под стеклом QR-код. Водитель сможет позвать вас без звонка и регистрации.</p>
      {error && <div className="park-error" role="alert">{error} <button onClick={sync}>Обновить</button></div>}
      {card === undefined ? !error && <p>Загружаем карточку…</p> : !card ?
        <section className="park-start">
          <ParkingCar/>
          <div>
            <h2>Мой автомобиль</h2>
            <p>Распечатайте карточку и включите уведомления в разделе «Парковка» на Android. На сигнал можно ответить прямо из уведомления или здесь.</p>
            <button className="park-primary" disabled={busy} onClick={() => void change("/card",{})}>
              <ScanLine size={19}/>Создать QR-код</button>
          </div>
        </section> :
        <div className="park-columns">
          <section>
            <h2>Мой автомобиль</h2>
            <div className="park-ticket">
              <PassGraphic card={card}/>
              <button type="button" className="park-switch" role="switch" aria-label="Принимать сигналы по QR-коду" aria-checked={card.live}
                disabled={busy} onClick={() => void change("/card/switch", {live: !card.live, version: card.version})}>
                <span>{card.live ? "QR-код активен" : "QR-код отключён"}</span><i/>
              </button>
            </div>
            <button disabled={busy} className="park-primary" onClick={() => window.print()}><Printer size={18}/>Распечатать карточку</button>
            <p className="park-note">Размер 110 × 60 мм. Выберите масштаб 100% и отключите колонтитулы. Можно сохранить в PDF.</p>
            <div className="park-row">
              <button disabled={busy} onClick={copyLink}>{copy ? <Check/> : <Copy/>}{copy ? "Скопировано" : "Ссылка"}</button>
              <button disabled={busy} onClick={() => ask(true)}><RefreshCw/>Заменить QR</button>
            </div>
            {createPortal(<div className="park-print"><PassGraphic card={card}/></div>, document.body)}
          </section>
          <section>
            <h2>Сигналы</h2>
            <div className="park-feed" aria-live="polite">
              {entries.length === 0 && <div className="park-center">
                <span className="park-orb">{card.live ? <Bell/> : <LockKeyhole/>}</span>
                <h3>{card.live ? "Сигналов пока нет" : "Связь на паузе"}</h3>
                <p>{card.live ? "Когда кто-то напишет, здесь появятся варианты ответа." : "Включите приём сигналов, чтобы карточка снова заработала."}</p>
              </div>}
              {entries.map(row => {
                const preset = reasons[row.reason];
                const url = "/signals/" + row.id;
                return <article className="park-signal" key={row.id}>
                  <small><MessageCircle size={16}/>Сообщение с парковки · {new Date(row.created_at*1000).toLocaleTimeString("ru", {hour:"2-digit",minute:"2-digit"})}</small>
                  <h3>{preset.title}</h3>
                  {row.answer === null ? preset.replies.map((reply,i) =>
                    <button className={i ? "park-secondary" : "park-primary"} disabled={busy} key={i}
                      onClick={() => void change(url + "/reply", {answer:i})}>{reply}</button>) :
                    <div className="park-bubble mine"><small>Ваш ответ</small>{preset.replies[row.answer]}</div>}
                  <button disabled={busy} className="park-link" onClick={() => void change(url + "/close", {})}>
                    {row.answer === null ? "Закрыть без ответа" : "Завершить диалог"}</button>
                </article>;
              })}
            </div>
            <p className="park-hint"><Smartphone size={22}/>Чтобы получать сигналы с закрытым кабинетом, включите их в Твине на Android.</p>
            <p className="park-hint"><LockKeyhole size={20}/>Номера телефонов скрыты. Через 20 минут диалог закроется. Пауза завершит все диалоги.</p>
          </section>
          {confirm && <Modal title="Заменить QR-код?" onClose={() => ask(false)}>
            <p>Старая карточка перестанет работать, текущие диалоги закроются. Новый QR-код нужно будет распечатать заново.</p>
            <div className="park-confirm">
              <button className="park-secondary" onClick={() => ask(false)}>Отмена</button>
              <button className="park-primary" disabled={busy} onClick={() => void change("/card/rotate", {version:card.version})}>Заменить</button>
            </div>
          </Modal>}
        </div>}
    </div>
  );
}
