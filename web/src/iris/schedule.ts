import type { Renewal } from "../data";

// Calendar days, not local timestamps. A renewal on the 31st returns to the
// 31st after February. DST must not change the date or the notice period.
const day = 86400000;
export function localDay(date = new Date()) {
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / day;
}
export function iso(d: number) {
  return new Date(d * day).toISOString().slice(0, 10);
}
export function humanDay(d: number) {
  return new Date(d * day).toLocaleDateString("ru-RU", {
    timeZone: "UTC",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}
export function money(value: number) {
  return (value / 100).toLocaleString("ru-RU", {
    style: "currency",
    currency: "RUB",
    minimumFractionDigits: value % 100 ? 2 : 0,
  });
}
export function monthRange(today: number, offset = 0) {
  const d = new Date(today * day),
    y = d.getUTCFullYear(),
    m = d.getUTCMonth() + offset;
  return [Date.UTC(y, m, 1) / day, Date.UTC(y, m + 1, 1) / day] as const;
}
export function nextDue(r: Renewal, from = localDay()): number | undefined {
  if (!r.active) return;
  const start = Date.parse(r.first_date) / day;
  if (!Number.isInteger(start)) return;
  if (start >= from) return start;
  if (r.interval === "once") return;
  if (r.interval === "week") return start + Math.ceil((from - start) / 7) * 7;
  const step = { month: 1, quarter: 3, year: 12 }[r.interval];
  const anchor = new Date(start * day),
    now = new Date(from * day);
  const y = anchor.getUTCFullYear(),
    m = anchor.getUTCMonth();
  const elapsed = (now.getUTCFullYear() - y) * 12 + now.getUTCMonth() - m;
  const occurrence = (n: number) =>
    Math.min(
      Date.UTC(y, m + n * step, anchor.getUTCDate()),
      Date.UTC(y, m + n * step + 1, 0),
    ) / day;
  const n = Math.floor(elapsed / step);
  return occurrence(n) < from ? occurrence(n + 1) : occurrence(n);
}
export function upcoming(rows: Renewal[], today = localDay()) {
  return rows
    .flatMap((r) => {
      const due = nextDue(r, today);
      return due !== undefined && due - today <= r.notice_days ? [{ due, r }] : [];
    })
    .sort((a, b) => a.due - b.due);
}
export function monthly(rows: Renewal[], today: number, offset: number) {
  const [from, to] = monthRange(today, offset);
  const charges = rows
    .flatMap((r) => {
      const out: { due: number; r: Renewal }[] = [];
      let due = nextDue(r, from);
      while (due !== undefined && due < to && out.length < 6) {
        out.push({ due, r });
        due = nextDue(r, due + 1);
      }
      return out;
    })
    .sort((a, b) => a.due - b.due);
  return { from, charges, total: charges.reduce((sum, c) => sum + c.r.amount_minor, 0) };
}
