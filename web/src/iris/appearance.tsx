import { useLayoutEffect, useState } from "react";
import { Modal } from "../ui";
import { Icon, Switch, Tool, type SymbolName } from "./parts";
import { features, extras, isIdea } from "./content";

const palettes = {
  iris: { name: "Фиолетовый", color: "#6245ec", paper: "#fbfaf8", ink: "#1b1921" },
  lilac: { name: "Сирень", color: "#7950b4", paper: "#fbf8fd", ink: "#24152f" },
  pine: { name: "Хвоя", color: "#067963", paper: "#f4faf6", ink: "#092621" },
  blue: { name: "Кобальт", color: "#265ce7", paper: "#f7f9ff", ink: "#0c1a35" },
};
const keys: string[] = ["password", "pay", "alias", "monitor", "inbox", "extension", "safe", "import", "phone"];
type Options = {
  theme: keyof typeof palettes;
  accent: string;
  scan: boolean;
  ideas: string[];
  order: string[];
  hidden: string[];
  compact: boolean;
  mask: boolean;
  asList: boolean;
  advanced: boolean;
};
const defaults: Options = {
  theme: "iris",
  accent: "",
  scan: false,
  ideas: Object.keys(extras),
  order: keys,
  hidden: [],
  compact: false,
  mask: false,
  asList: false,
  advanced: true,
};
const slot = "twin.appearance.v1";
function preferences(): Options {
  try {
    const v = JSON.parse(localStorage.getItem(slot) || "null");
    if (!v) return defaults;
    const hidden = keys.filter((k) => k !== "alias" && v.hidden.includes(k));
    const ideas = Object.keys(extras).filter((k) => v.ideas.includes(k));
    const order = Array.from(new Set<string>([...v.order, ...keys])).filter((k) =>
      keys.includes(k),
    );
    return {
      theme: Object.hasOwn(palettes, v.theme) ? v.theme : "iris",
      accent: typeof v.accent === "string" && /^#[a-f0-9]{6}$/i.test(v.accent) ? v.accent : "",
      scan: v.scan === true,
      ideas,
      hidden,
      order,
      compact: v.compact === true,
      mask: v.mask === true,
      asList: v.asList === true,
      advanced: v.advanced !== false,
    };
  } catch {
    return defaults;
  }
}
export function useDesign() {
  const [prefs, setPrefs] = useState(preferences);
  const set = (change: Partial<Options>) => setPrefs((prev) => ({ ...prev, ...change }));
  const enabled = (key: string) => !isIdea(key) || prefs.ideas.includes(key);
  const ordered = prefs.order
    .map((k) => features.find((f) => f.key === k)!)
    .filter((f) => enabled(f.key));
  const shown = ordered.filter((f) => !prefs.hidden.includes(f.key));
  const accent = prefs.accent || palettes[prefs.theme].color;
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = prefs.theme;
    const contrast = accent
      .slice(1)
      .match(/../g)!
      .reduce((sum, hex, i) => {
        const x = Number.parseInt(hex, 16) / 255;
        return (
          sum +
          [0.2126, 0.7152, 0.0722][i] *
            (x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4))
        );
      }, 0);
    root.style.setProperty("--accent", accent);
    root.style.setProperty("--on-accent", contrast > 0.2 ? "#191a2d" : "#fff");
    root.style.setProperty(
      "--link-ink",
      contrast > 0.2 ? "color-mix(in srgb,var(--accent),var(--ink) 60%)" : "var(--accent)",
    );
    try {
      localStorage.setItem(slot, JSON.stringify(prefs));
    } catch {
      /* Preferences remain in this tab. */
    }
  }, [prefs, accent]);
  return { prefs, set, enabled, ordered, shown, accent };
}
export type Design = ReturnType<typeof useDesign>;

export function Appearance({ design, close }: { design: Design; close: () => void }) {
  const { prefs, set, ordered, shown, accent, enabled } = design;
  const [arrange, edit] = useState(false);
  const toggle = (list: string[], key: string) =>
    list.includes(key) ? list.filter((k) => k !== key) : [...list, key];
  function move(index: number, offset: number) {
    const order = [...prefs.order],
      a = order.indexOf(ordered[index].key),
      b = order.indexOf(ordered[index + offset].key);
    order[a] = ordered[index + offset].key;
    order[b] = ordered[index].key;
    set({ order });
  }
  const routes: [string, string, SymbolName][] = [
    ["site", "Сайт", "Globe"],
    ["plans", "Тарифы", "Tags"],
    ["login", "Вход", "LogIn"],
    ["app/cards", "Кабинет", "Grid2X2"],
  ];
  return (
    <Modal
      title={arrange ? "Порядок функций" : "Оформление"}
      className="design-panel"
      onClose={close}
    >
      {arrange ? (
        <>
          <p className="dlg-desc">
            Стрелки меняют порядок в меню и галерее. Значок глаза скрывает пункт на витрине.
            Маски всегда доступны.
          </p>
          <div className="arrange-list">
            {ordered.map(({ key, symbol, title }, i) => {
              const hidden = prefs.hidden.includes(key);
              return (
                <div key={key} className={"order-row " + (hidden ? "is-hidden" : "")}>
                  <span className="menu-pin">
                    <Icon name={symbol} size={17} />
                  </span>
                  <b>{title}</b>
                  <div className="row">
                    <Tool
                      name="ArrowUp"
                      size={16}
                      className="round app-small"
                      label={"Выше · " + title}
                      onClick={() => move(i, -1)}
                      disabled={!i}
                    />
                    <Tool
                      name="ArrowDown"
                      size={16}
                      className="round app-small"
                      label={"Ниже · " + title}
                      onClick={() => move(i, 1)}
                      disabled={i === ordered.length - 1}
                    />
                    <Tool
                      name={hidden ? "EyeOff" : "Eye"}
                      size={16}
                      className="round app-small"
                      label={(hidden ? "Показать" : "Скрыть") + " · " + title}
                      onClick={() => set({ hidden: toggle(prefs.hidden, key) })}
                      disabled={key === "alias"}
                    />
                  </div>
                </div>
              );
            })}
          </div>
          <div className="arrange-count">
            На сайте · {shown.length} из {ordered.length}
          </div>
          <div className="between">
            <button className="textlink small" onClick={() => set({ order: keys, hidden: [] })}>
              Сбросить
            </button>
            <button className="app-btn dark" onClick={() => edit(false)}>
              Готово
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="dlg-desc">Цвет и набор функций сохранятся в этом браузере.</p>
          <div className="jump">
            {routes.map(([path, label, symbol]) => (
              <a
                href={"#" + path}
                key={path}
                onClick={close}
                className={
                  (location.hash.slice(1) || "site").startsWith(path.split("/")[0])
                    ? "chosen"
                    : ""
                }
              >
                <Icon name={symbol} />
                {label}
              </a>
            ))}
          </div>
          <h3 className="studio-heading">Цвета</h3>
          <div className="color-picks">
            {(Object.keys(palettes) as Options["theme"][]).map((theme) => {
              const { paper, ink, color, name } = palettes[theme];
              return (
                <button
                  key={theme}
                  className="swatch"
                  aria-pressed={prefs.theme === theme && !prefs.accent}
                  onClick={() => set({ theme, accent: "" })}
                >
                  <i style={{ background: paper, color: ink }}>
                    <b style={{ background: color }} />
                    <em>Aa</em>
                  </i>
                  {name}
                </button>
              );
            })}
          </div>
          <label className="picker">
            Свой акцент<span>{accent.toUpperCase()}</span>
            <input
              aria-label="Цвет акцента"
              type="color"
              value={accent}
              onChange={(e) => set({ accent: e.target.value })}
            />
          </label>
          <h3 className="studio-heading">Первый экран</h3>
          <div className="picks">
            <button aria-pressed={!prefs.scan} onClick={() => set({ scan: false })}>
              Добавить сайт
            </button>
            <button aria-pressed={prefs.scan} onClick={() => set({ scan: true })}>
              Пример проверки
            </button>
          </div>
          <h3 className="studio-heading">Кабинет</h3>
          <div className="option-box">
            <div className="between">Все функции<Switch value={prefs.advanced} label="Все функции" toggle={()=>set({advanced:!prefs.advanced})}/></div>
            <div className="between">Скрывать адреса в списках<Switch value={prefs.mask} label="Скрывать адреса в списках" toggle={()=>set({mask:!prefs.mask})}/></div>
          </div>
          <h3 className="studio-heading">Функции</h3>
          <div className="picks">
            <button aria-pressed={!prefs.ideas.length} onClick={() => set({ ideas: [] })}>
              Основные
            </button>
            <button
              aria-pressed={prefs.ideas.length === Object.keys(extras).length}
              onClick={() => set({ ideas: Object.keys(extras) })}
            >
              Все с идеями
            </button>
          </div>
          <div className="option-box">
            {Object.entries(extras).map(([key, label]) => (
              <div className="between" key={key}>
                <div className="row">
                  <Icon name={features.find((f) => f.key === key)!.symbol} size={17} />
                  {label}
                </div>
                <Switch
                  value={enabled(key)}
                  label={label}
                  toggle={() => set({ ideas: toggle(prefs.ideas, key) })}
                />
              </div>
            ))}
          </div>
          <button className="reorder-link" onClick={() => edit(true)}>
            <Icon name="ListOrdered" size={17} />
            Меню и порядок функций
          </button>
          <p className="muted-mini">
            Идеи показаны на примерах. Настройки оформления не влияют на защиту аккаунта.
          </p>
          <div className="studio-actions">
            <button className="app-btn dark" onClick={close}>
              Готово
            </button>
            <Tool
              className="round app-small"
              name="RotateCcw"
              label="Вернуть исходное оформление"
              onClick={() => set(defaults)}
            />
          </div>
          <div className="between studio-footer">
            <a href="#privacy" className="textlink" onClick={close}>
              Приватность
            </a>
            <span>
              Панель · <kbd>D</kbd>
            </span>
          </div>
        </>
      )}
    </Modal>
  );
}
