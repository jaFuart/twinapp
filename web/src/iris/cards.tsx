import { useEffect, useRef, useState } from "react";
import { api, type Identity, type Space } from "../data";
import { categories, categoryOf, Icon, ServiceLogo, Tool, type SymbolName } from "./parts";
import { pages, type Page } from "./navigation";
import type { Design } from "./appearance";

type Meta = { star?: boolean; folder?: "ignored" | "trash" | "active"; category?: string };
type Store = Record<string, Meta>;
function read(slot: string): Store {
  try {
    const raw = JSON.parse(localStorage.getItem(slot) || "{}");
    if (!raw || typeof raw !== "object") return {};
    const entries: Store = {};
    for (const [id, v] of Object.entries(raw)) {
      if (!/^[a-z0-9-]{1,48}$/i.test(id) || !v || typeof v !== "object") continue;
      const m = v as Meta;
      entries[id] = {
        star: m.star === true,
        category: m.category && categories.includes(m.category) ? m.category : undefined,
        folder: m.folder === "ignored" || m.folder === "trash" ? m.folder : "active",
      };
    }
    return entries;
  } catch {
    return {};
  }
}
// Old browser preferences are migrated once. Real accounts use server revisions thereafter.
export function useOrganizer(space: Space, demo: boolean, reload: () => Promise<void>, notify: (message: string) => void) {
  const slot = "twin.organizer.v1." + (demo ? "demo" : space.userId || "");
  const [cache, setCache] = useState(() => ({ slot, items: read(slot) }));
  const items = cache.slot === slot ? cache.items : read(slot);
  const pending = useRef(new Map<string, Promise<number | null>>());
  const [, redraw] = useState(0);
  const scope = useRef(slot);
  scope.current = slot;
  function saving(c: Identity) { return pending.current.has(slot + ":" + c.id); }
  useEffect(() => {
    const sync = () => setCache({slot, items: read(slot)});
    sync();
    if (demo) {
      window.addEventListener("storage", sync);
      return () => window.removeEventListener("storage", sync);
    }
    const legacy = read(slot);
    const candidates = space.identities.filter(c => legacy[c.id] && c.organizer?.version === 0);
    if (!candidates.length) return;
    let cancelled = false;
    async function migrate() {
      for (const c of candidates) {
        if (cancelled) return;
        await api("/identities/" + c.id + "/organizer", "PATCH",
          {...legacy[c.id], version: 0, importing: true});
      }
      if (!cancelled) {
        await reload();
        if (!cancelled) try { localStorage.removeItem(slot); sync(); } catch { /* Optional cleanup. */ }
      }
    }
    migrate().catch(() => { if (!cancelled) notify("Не удалось перенести категории. Обновите страницу для повтора."); });
    return () => { cancelled = true; };
  }, [slot, demo]);
  function get(c: Identity) {
    const m = !demo && c.organizer?.version ? c.organizer : items[c.id];
    return {
      category: m?.category || categoryOf(c),
      star: m?.star ?? (demo && ["c0", "c2", "c5"].includes(c.id)),
      folder: m?.folder || "active",
    };
  }
  async function change(c: Identity, patch: Meta) {
    if (demo) {
      const next = { ...items, [c.id]: { ...items[c.id], ...patch } };
      setCache({ slot, items: next });
      try { localStorage.setItem(slot, JSON.stringify(next)); } catch { /* Optional preview persistence. */ }
      return true;
    }
    // Serialize edits made in one tab. A conflict with another device cancels the queued edits.
    const key = slot + ":" + c.id;
    const previous = pending.current.get(key) || Promise.resolve(c.organizer?.version || 0);
    const task = previous.then(async version => {
      if (version === null || scope.current !== slot) return null;
      try {
        const updated = await api<Identity>("/identities/" + c.id + "/organizer", "PATCH", {version, ...patch});
        if (scope.current !== slot) return null;
        await reload();
        return updated.organizer!.version;
      } catch (e) {
        if (scope.current === slot) {
          notify((e as Error).message);
          await reload().catch(() => {});
        }
        return null;
      }
    });
    pending.current.set(key, task);
    redraw(n=>n+1);
    try { return (await task) !== null && scope.current === slot; }
    finally {
      if(pending.current.get(key)===task){
        pending.current.delete(key);
        redraw(n=>n+1);
      }
    }
  }
  return { get, change, saving };
}
export type Organizer = ReturnType<typeof useOrganizer>;
type CardsProps = {
  space: Space;
  page: Page;
  query: string;
  reset: () => void;
  open: (c: Identity) => void;
  copy: (value: string) => void;
  create: () => void;
  importCsv: () => void;
  design: Design;
  organizer: Organizer;
  demo: boolean;
};
const headings: Partial<Record<Page, [SymbolName, string, string]>> = {
  cards: [
    "Grid2X2",
    "Масок пока нет",
    "Создайте маску, чтобы получить отдельный адрес для сайта.",
  ],
  ignored: ["UserRoundX", "Скрытых масок нет", "Скрытые маски можно вернуть в общий список."],
  trash: [
    "Trash2",
    "Корзина пуста",
    "Здесь появятся маски, перенесённые в корзину.",
  ],
  fav: ["Bookmark", "В избранном пока пусто", "Добавьте маску в избранное с помощью закладки."],
};
export const matches = (c: Identity, q: string) =>
  [c.label, c.site_host, c.login_origin, c.email_alias.address].some((v) =>
    v?.toLowerCase().includes(q),
  );
export function Cards({
  space,
  page,
  query,
  reset,
  open,
  copy,
  create,
  importCsv,
  design,
  organizer,
  demo,
}: CardsProps) {
  const [category, choose] = useState(""),
    [order, sort] = useState("recent"),
    [state, filter] = useState("all");
  const { asList, mask } = design.prefs;
  const { get, change } = organizer;
  const q = query.toLowerCase().trim();
  const list = space.identities.filter((c) => {
    const m = get(c);
    return (
      (page === "fav"
        ? m.star && m.folder === "active"
        : m.folder === (page === "cards" ? "active" : page)) &&
      (!category || m.category === category) &&
      (state === "all" || state === c.email_alias.state) &&
      (matches(c, q) || m.category.toLowerCase().includes(q))
    );
  });
  if (order === "abc") list.sort((a, b) => a.label.localeCompare(b.label, "ru"));
  if (order === "fav") list.sort((a, b) => Number(get(b).star) - Number(get(a).star));
  const labels: Record<string, string> = {
    recent: "Недавние",
    abc: "По имени",
    fav: "Сначала избранное",
  };
  const filtered = !!(q || category || state !== "all");
  const [symbol, title, info] = headings[page]!;
  useEffect(() => {
    choose("");
    filter("all");
  }, [page]);
  return (
    <div className="cards-page">
      <div className="card-toolbar between">
        <h1>
          {page === "cards" ? (
            <>
              <Icon
                name={
                  q
                    ? "Search"
                    : order === "abc"
                      ? "ArrowUpDown"
                      : order === "fav"
                        ? "Bookmark"
                        : "History"
                }
                size={17}
              />{" "}
              {q ? "Результаты" : labels[order]}
            </>
          ) : (
            <>
              <Icon name={symbol} /> {pages[page]}
            </>
          )}
        </h1>
        <div className="row">
          <label className="opt-select">
            <Icon name="ListFilter" size={16} />
            <select
              aria-label="Категория"
              value={category}
              onChange={(e) => choose(e.target.value)}
            >
              <option value="">Все категории</option>
              {categories.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            <Icon name="ChevronDown" size={13} />
          </label>
          <label className="opt-select order-select">
            <Icon name="ArrowUpDown" size={16} />
            <select
              aria-label="Сортировка"
              value={order}
              onChange={(e) => sort(e.target.value)}
            >
              <option value="recent">Недавние</option>
              <option value="abc">По имени</option>
              <option value="fav">Избранное</option>
            </select>
          </label>
          <Tool
            name={asList ? "Grid2X2" : "List"}
            label={asList ? "Показать сеткой" : "Показать списком"}
            className="app-small round"
            onClick={() => design.set({ asList: !asList })}
          />
        </div>
      </div>
      {space.forwarding.inbound_paused && (
        <div className="mail-status" role="status">
          <Icon name="MailWarning" size={16} />
          <span>
            <b>Приём почты приостановлен.</b> Можно создавать адреса и сохранять пароли. Письма
            и коды с сайтов пока не приходят.
          </span>
        </div>
      )}
      {page === "trash" && !!list.length && (
        <p className="lead">
          Маски можно вернуть в список без включения приёма писем. Для
          безвозвратного удаления откройте нужную маску.
        </p>
      )}
      <div id="tiles">
        {list.length ? (
          <div className={"tile-grid " + (asList ? "as-list" : "")}>
            {list.map((c) => {
              const meta = get(c);
              return (
                <article className="identity" key={c.id}>
                  <button
                    className="tile-open"
                    onClick={() => open(c)}
                    aria-label={"Открыть контакт " + c.label}
                  >
                    <ServiceLogo contact={c} />
                    <div className="tile-info">
                      <strong className="ell" title={c.label}>
                        {c.label}
                      </strong>
                      <small className="ell" title={mask ? undefined : c.email_alias.address}>
                        {mask ? "••••@••••" : c.email_alias.address}
                      </small>
                      {design.prefs.advanced && (
                        <small className="ell">
                          {c.email_alias.state !== "active"
                            ? "Приём отключён"
                            : demo && c.demoPhone && !mask
                              ? c.demoPhone
                              : c.login_origin || c.site_host || meta.category}
                        </small>
                      )}
                    </div>
                  </button>
                  {meta.folder === "active" && (
                    <Tool
                      name={meta.star ? "BookmarkCheck" : "Bookmark"}
                      label={meta.star ? "Убрать из избранного" : "В избранное"}
                      aria-pressed={meta.star}
                      disabled={organizer.saving(c)}
                      onClick={() => change(c, { star: !meta.star })}
                      className={"tile-star round " + (meta.star ? "saved" : "")}
                      size={16}
                    />
                  )}
                  <div className="tile-tools">
                    <Tool
                      name="Copy"
                      label={"Скопировать адрес " + c.label}
                      size={15}
                      onClick={() => copy(c.email_alias.address)}
                    />
                    <Tool
                      name="Ellipsis"
                      label={"Подробности · " + c.label}
                      size={16}
                      onClick={() => open(c)}
                    />
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="empty">
            <span>
              <Icon name={filtered ? "Search" : symbol} size={62} />
            </span>
            <h2>{filtered ? "Ничего не найдено" : title}</h2>
            <p>{filtered ? "Попробуйте другое название или снимите фильтры." : info}</p>
            {filtered ? (
              <button
                className="app-btn dark"
                onClick={() => {
                  choose("");
                  filter("all");
                  reset();
                }}
              >
                Сбросить
              </button>
            ) : page === "cards" ? (
              <button className="app-btn dark" onClick={create}>
                Новая маска
              </button>
            ) : (
              <a className="app-btn dark" href={demo ? "#demo/cards" : "#app/cards"}>
                Все маски
              </a>
            )}
          </div>
        )}
      </div>
      {page === "cards" && (
        <div className="cards-meta">
          <a href={demo ? "#demo/plans" : "#app/plans"}>
            Тариф {space.subscription.name} · {space.quota.used} из {space.quota.limit} адресов
          </a>
          <div className="row wrap">
            <select
              aria-label="Состояние контакта"
              value={state}
              onChange={(e) => filter(e.target.value)}
            >
              <option value="all">Все состояния</option>
              <option value="active">Активные</option>
              <option value="disabled">Отключённые</option>
            </select>
            <button onClick={importCsv} className="chip-btn">
              <Icon name="FileSpreadsheet" size={15} />
              Импорт CSV
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
