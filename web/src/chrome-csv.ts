export interface ChromeCsvRow {
  row: number;
  name: string;
  origin: string;
  username: string;
  password: string;
  issue?: string;
}

type Column = "name" | "url" | "username" | "password";
const required = ["url", "username", "password"] as const;
const invalidText = /[\u0000\uD800-\uDFFF]/u;
const limitBytes = 8 * 1024 * 1024;
const limitRows = 3000;

function isBreak(char: string) {
  return char === "\r" || char === "\n";
}

// Stream fields so an oversized row of commas does not allocate an array of empty cells.
function* csvFields(text: string) {
  let pos = text.charCodeAt(0) === 0xfeff ? 1 : 0;
  let line = 1;
  while (pos < text.length) {
    const row = line;
    for (let index = 0; ; index++) {
      const quoted = text[pos] === '"';
      let value: string;
      if (quoted) {
        const start = ++pos;
        let closed = false;
        while (pos < text.length) {
          const ch = text[pos++];
          if (isBreak(ch)) {
            if (ch === "\r" && text[pos] === "\n") pos++;
            line++;
          } else if (ch === '"') {
            if (text[pos] === '"') pos++;
            else {
              closed = true;
              break;
            }
          }
        }
        if (!closed)
          throw new Error(`Строка ${row}: в CSV не закрыта кавычка.`);
        value = text.slice(start, pos - 1).replaceAll('""', '"');
        if (pos < text.length && text[pos] !== "," && !isBreak(text[pos])) {
          throw new Error(
            `Строка ${row}: после закрывающей кавычки ожидается запятая или конец записи.`,
          );
        }
      } else {
        const start = pos;
        while (pos < text.length && text[pos] !== "," && !isBreak(text[pos])) {
          if (text[pos] === '"')
            throw new Error(
              `Строка ${row}: кавычка внутри неэкранированного поля CSV.`,
            );
          pos++;
        }
        value = text.slice(start, pos);
      }

      const last = text[pos] !== ",";
      if (index !== 0 || !last || quoted || value.trim() !== "") {
        yield { row, index, value, last };
      }
      if (!last) {
        pos++;
        continue;
      }
      if (pos < text.length) {
        if (text[pos++] === "\r" && text[pos] === "\n") pos++;
        line++;
      }
      break;
    }
  }
}

function webOrigin(raw: string): string {
  const address = raw.trim();
  // URL() repairs missing slashes or embedded tabs. Require an unambiguous authority.
  const authority = /^https?:\/\/([^/?#]+)/i.exec(address)?.[1];
  if (
    !authority ||
    authority.includes("@") ||
    /[\\\u0000-\u0020\u007f]/.test(authority) ||
    /[\r\n\t]/.test(address)
  )
    return "";
  try {
    const url = new URL(address);
    if (url.username || url.password || url.port === "0") return "";
    const host = url.hostname.replace(/\.+$/, "");
    const labels = host.split(".");
    if (
      host.length > 253 ||
      labels.length < 2 ||
      /^\d+$/.test(labels[labels.length - 1]) ||
      labels.some(
        (label) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label),
      )
    )
      return "";
    url.hostname = host;
    return url.origin;
  } catch {
    return "";
  }
}

function tooLong(value: string, limit: number): boolean {
  return (
    value.length > limit * 2 ||
    (value.length > limit && [...value].length > limit)
  );
}

export function parseChromeCsv(text: string): ChromeCsvRow[] {
  if (
    text.length > limitBytes ||
    new TextEncoder().encode(text).length > limitBytes
  ) {
    throw new Error("Размер CSV превышает 8 МиБ.");
  }
  const headers = new Map<number, Column>();
  const seen = new Set<Column>();
  let width = 0;
  let record: Partial<Record<Column, string>> = {};
  const rows: ChromeCsvRow[] = [];

  for (const { row, index, value, last } of csvFields(text)) {
    if (!width) {
      const key = value.trim().toLowerCase();
      if (
        key === "name" ||
        key === "url" ||
        key === "username" ||
        key === "password"
      ) {
        if (seen.has(key))
          throw new Error(`В заголовке CSV повторяется столбец ${key}.`);
        headers.set(index, key);
        seen.add(key);
      }
      if (last) {
        if (required.some((key) => !seen.has(key))) {
          throw new Error(
            "Нужен CSV Chrome со столбцами url, username и password, разделёнными запятыми.",
          );
        }
        width = index + 1;
      }
      continue;
    }

    const column = headers.get(index);
    if (column) record[column] = value;
    if (!last) continue;
    if (rows.length === limitRows)
      throw new Error("За один раз можно импортировать до 3000 записей.");
    if (index >= width) {
      // The field alignment is unknown. A putative login or title may actually be a password.
      rows.push({
        row,
        name: "",
        origin: "",
        username: "",
        password: "",
        issue: "Лишние столбцы в строке.",
      });
    } else {
      const origin = webOrigin(record.url ?? "");
      const username = record.username ?? "";
      const password = record.password ?? "";
      // Check the whole source before truncation. Some exports repeat a secret in the title.
      const source = record.name ?? "";
      const sensitive = [username, password].some((value) =>
        value.trim() && source.toLowerCase().includes(value.trim().toLowerCase()),
      );
      const name = sensitive ? (origin ? new URL(origin).hostname : "") :
          source.trim().match(/^.{0,80}/su)?.[0] ?? "";
      let issue: string | undefined;
      if (!origin)
        issue =
          "Нужен адрес http:// или https:// с доменным именем, без встроенного логина и пароля.";
      else if (!password) issue = "Пустой пароль.";
      else if (tooLong(password, 1024)) issue = "Пароль длиннее 1024 символов.";
      else if (tooLong(username, 254)) issue = "Логин длиннее 254 символов.";
      else if (
        invalidText.test(name) ||
        invalidText.test(username) ||
        invalidText.test(password)
      )
        issue = "Название, логин или пароль содержат недопустимый символ.";
      rows.push({
        row,
        name,
        origin,
        username,
        password: issue ? "" : password,
        ...(issue && { issue }),
      });
    }
    record = {};
  }
  if (!width)
    throw new Error(
      "Файл CSV пуст. Выберите экспорт из менеджера паролей Chrome.",
    );
  return rows;
}
