import type { ButtonHTMLAttributes } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  ArrowUpRight,
  BellOff,
  BookOpen,
  Bookmark,
  BookmarkCheck,
  BriefcaseBusiness,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Chrome,
  CircleHelp,
  CircleUserRound,
  ContactRound,
  Copy,
  CreditCard,
  Dumbbell,
  Ellipsis,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Fingerprint,
  Globe,
  Grid2X2,
  History,
  House,
  Inbox,
  KeyRound,
  Laptop,
  Layers,
  LifeBuoy,
  Link,
  List,
  ListChecks,
  ListFilter,
  ListOrdered,
  LockKeyhole,
  LogIn,
  LogOut,
  Mail,
  MailCheck,
  MailOpen,
  MailPlus,
  MailWarning,
  Menu,
  MessageCircle,
  MessageSquare,
  MousePointerClick,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Pencil,
  Phone,
  PhoneCall,
  PhoneOff,
  Play,
  Plus,
  Puzzle,
  RefreshCw,
  RotateCcw,
  ScanEye,
  ScanFace,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Smartphone,
  Sparkle,
  SquarePen,
  Tag,
  Tags,
  Timer,
  Trash2,
  TriangleAlert,
  Undo2,
  UserRound,
  UserRoundSearch,
  UserRoundX,
  Wifi,
  X,
  Zap,
} from "lucide-react";
import type { Identity } from "../data";

const glyphs = {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  ArrowUpRight,
  BellOff,
  BookOpen,
  Bookmark,
  BookmarkCheck,
  BriefcaseBusiness,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Chrome,
  CircleHelp,
  CircleUserRound,
  ContactRound,
  Copy,
  CreditCard,
  Dumbbell,
  Ellipsis,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Fingerprint,
  Globe,
  Grid2X2,
  History,
  House,
  Inbox,
  KeyRound,
  Laptop,
  Layers,
  LifeBuoy,
  Link,
  List,
  ListChecks,
  ListFilter,
  ListOrdered,
  LockKeyhole,
  LogIn,
  LogOut,
  Mail,
  MailCheck,
  MailOpen,
  MailPlus,
  MailWarning,
  Menu,
  MessageCircle,
  MessageSquare,
  MousePointerClick,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Pencil,
  Phone,
  PhoneCall,
  PhoneOff,
  Play,
  Plus,
  Puzzle,
  RefreshCw,
  RotateCcw,
  ScanEye,
  ScanFace,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Smartphone,
  Sparkle,
  SquarePen,
  Tag,
  Tags,
  Timer,
  Trash2,
  TriangleAlert,
  Undo2,
  UserRound,
  UserRoundSearch,
  UserRoundX,
  Wifi,
  X,
  Zap,
};
export type SymbolName = keyof typeof glyphs;
export function Icon({ name, size = 18 }: { name: SymbolName; size?: number | string }) {
  const Glyph = glyphs[name];
  return (
    <Glyph
      aria-hidden="true"
      focusable="false"
      className="icon"
      size={size}
      strokeWidth={1.75}
    />
  );
}
type ToolProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  name: SymbolName;
  label: string;
  size?: number;
};
export function Tool({ name, label, size = 18, className = "round", ...props }: ToolProps) {
  return (
    <button type="button" className={className} aria-label={label} title={label} {...props}>
      <Icon name={name} size={size} />
    </button>
  );
}
export function Mark() {
  return (
    <svg className="logo" aria-hidden="true" viewBox="0 0 44 34" fill="none">
      <rect
        x="3"
        y="5"
        width="23"
        height="24"
        rx="8.6"
        transform="rotate(-9 14.5 17)"
        stroke="currentColor"
        strokeWidth="5.6"
        opacity=".62"
      />
      <rect
        x="18"
        y="5"
        width="23"
        height="24"
        rx="8.6"
        transform="rotate(9 29.5 17)"
        stroke="currentColor"
        strokeWidth="5.6"
      />
    </svg>
  );
}
export function Logo() {
  return (
    <span className="brand">
      <Mark />
      <span className="word">twin</span>
    </span>
  );
}
export function Brand() {
  return (
    <a href="#site" className="brand" aria-label="Твин — на сайт">
      <Mark />
      <span className="word">twin</span>
    </a>
  );
}
export function Pic({ name }: { name: string }) {
  return <div className={"pic pic-" + name} role="presentation" />;
}
export function Gauge({
  label = "Защищено",
  sub = "Ваши данные",
  angle = 40,
}: {
  label?: string;
  sub?: string;
  angle?: number;
}) {
  return (
    <div className="meter">
      <svg aria-hidden="true" viewBox="0 0 200 112">
        <path
          d="M10 100 A90 90 0 0 1 190 100"
          fill="none"
          stroke="currentColor"
          strokeOpacity=".23"
          strokeWidth="19"
        />
        <path
          d="M10 100 A90 90 0 0 1 55 22"
          fill="none"
          stroke="var(--gauge-start)"
          strokeWidth="19"
        />
        <path
          d="M55 22 A90 90 0 0 1 104 10"
          fill="none"
          stroke="var(--gauge-mid)"
          strokeWidth="19"
        />
        <path
          d="M104 10 A90 90 0 0 1 158 31"
          fill="none"
          stroke="var(--gauge-end)"
          strokeWidth="19"
        />
        <rect
          x="96"
          y="1"
          width="8"
          height="25"
          rx="4"
          fill="var(--gauge-tip)"
          stroke="white"
          strokeWidth="2.6"
          transform={"rotate(" + angle + " 100 100)"}
        />
      </svg>
      <div>
        <b>{label}</b>
        <small>{sub}</small>
      </div>
    </div>
  );
}
export function Trend() {
  return (
    <svg aria-hidden="true" viewBox="0 0 240 110" width="100%">
      <g fill="none" strokeWidth="2.7" strokeLinecap="round">
        <path d="M4 98H236 M4 63H236 M4 28H236" stroke="#aaa" opacity=".22" />
        <path d="M5 92C42 90 36 60 72 68S123 26 148 34 175 24 198 25L235 7" stroke="#238d81" />
        <path
          d="M5 94C50 94 52 62 89 78S140 40 158 49 186 36 215 39L235 22"
          stroke="var(--accent)"
        />
        <path d="M5 95C44 91 45 69 80 82S139 55 157 63 205 49 235 47" stroke="#a597e4" />
        <path d="M5 98C40 95 92 85 115 90S156 85 183 89L235 71" stroke="#5787cc" />
      </g>
    </svg>
  );
}
export function Switch({
  value,
  label,
  toggle,
}: {
  value: boolean;
  label: string;
  toggle: () => void;
}) {
  return (
    <button
      type="button"
      className="switch"
      role="switch"
      aria-label={label}
      aria-checked={value}
      onClick={toggle}
    >
      <i />
    </button>
  );
}
export function Plastic({ paused = false }: { paused?: boolean }) {
  return (
    <div className={"plastic " + (paused ? "frozen" : "")}>
      <div className="between">
        <Logo />
        <Icon name={paused ? "LockKeyhole" : "Wifi"} size={25} />
      </div>
      <span className="chip" />
      <strong>•••• &nbsp; •••• &nbsp; •••• &nbsp; 1842</strong>
      <small>{paused ? "ПРИОСТАНОВЛЕНА" : "ВИРТУАЛЬНАЯ КАРТА"}</small>
    </div>
  );
}
export const categories = [
  "Покупки",
  "Подписки",
  "Общение",
  "Поездки",
  "Работа",
  "Доставка",
  "Без категории",
];
// Resolve brand marks locally. A third-party favicon request would disclose the user's sites.
const companies: Record<string, [string, string, string, string]> = {
  Яндекс: ["#6748d2", "Я", "yandex.ru", "Поездки"],
  Avito: ["#f1f0f8", "●", "avito.ru", "Покупки"],
  Ozon: ["#3664d6", "ozon", "ozon.ru", "Покупки"],
  Telegram: ["#3583bb", "↗", "telegram.org", "Общение"],
  Кинопоиск: ["#8a52b8", "К", "kinopoisk.ru", "Подписки"],
  VK: ["#416ec8", "vk", "vk.com", "Общение"],
  Wildberries: ["#8e419a", "WB", "wildberries.ru", "Покупки"],
  "hh.ru": ["#7259ae", "hh", "hh.ru", "Работа"],
  Figma: ["#251f39", "F", "figma.com", "Работа"],
  Ламода: ["#19152a", "la", "lamoda.ru", "Покупки"],
  "Додо Пицца": ["#307d72", "Д", "dodopizza.ru", "Доставка"],
  Okko: ["#5839ae", "o", "okko.tv", "Подписки"],
};
export function companyFor(contact: Identity) {
  const host = contact.site_host?.toLowerCase().replace(/^www\./, "");
  return (
    Object.keys(companies).find(
      (key) => host === companies[key][2] || host?.endsWith("." + companies[key][2]),
    ) || ""
  );
}
export function categoryOf(contact: Identity) {
  return companies[companyFor(contact)]?.[3] || categories[categories.length - 1];
}
export function draftSite(input: string) {
  const value = input.trim();
  if (!value) return { site: "", label: "" };
  let site = "";
  if (value.includes(".") && !/\s/.test(value)) {
    try {
      const url = new URL(/^https?:\/\//i.test(value) ? value : "https://" + value);
      if (!url.username && !url.password && !url.port && url.hostname.includes("."))
        site = url.hostname;
    } catch {
      /* A service name can contain a dot. */
    }
  }
  const known = Object.keys(companies).find(
    (key) =>
      key.toLowerCase() === value.toLowerCase() ||
      companies[key][2] === site.replace(/^www\./, ""),
  );
  return {
    site: site || (known ? companies[known][2] : ""),
    label:
      known || site || (value.includes("://") || value.includes("@") ? "" : value.slice(0, 80)),
  };
}
export function ServiceLogo({ contact, name = "" }: { contact?: Identity; name?: string }) {
  const key = contact ? companyFor(contact) : name;
  const initial = Array.from((contact?.label || name).trim() || "Т")[0].toLocaleUpperCase();
  const [color, letter] = Object.hasOwn(companies, key) ? companies[key] : ["#7861c8", initial];
  return (
    <span className="service-logo" style={{ background: color }} aria-hidden="true">
      {key === "Avito" ? (
        <span className="avito-mark">
          <i />
          <i />
          <i />
          <i />
        </span>
      ) : key === "Telegram" ? (
        <Icon name="Send" size="0.49em" />
      ) : key === "Figma" ? (
        <span className="figma-mark">
          <i />
          <i />
          <i />
          <i />
          <i />
        </span>
      ) : (
        <b
          style={{
            fontSize: (letter.length === 1 ? 0.59 : letter.length === 2 ? 0.41 : 0.279) + "em",
          }}
        >
          {letter}
        </b>
      )}
    </span>
  );
}
