export type CheckInput = { id: string; password: string };
export type Finding = {
  id: string;
  weak: boolean;
  repeated: boolean;
  exposed: boolean | null;
};
export type CheckResult = {
  total: number;
  issues: Finding[];
  unavailable: number;
  online: boolean;
};

// This digest only implements the public Pwned Passwords lookup protocol.
// It is not a storage format. Only a padded prefix query leaves the device.
export async function inBreachList(password: string, signal: AbortSignal) {
  const bytes = new TextEncoder().encode(password);
  const digest = await crypto.subtle.digest("SHA-1", bytes).finally(() => bytes.fill(0));
  const hex = Array.from(new Uint8Array(digest), (n) => n.toString(16).padStart(2, "0"))
    .join("")
    .toUpperCase();
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal.throwIfAborted();
  signal.addEventListener("abort", cancel, { once: true });
  const timer = setTimeout(cancel, 9000);
  try {
    const response = await fetch("https://api.pwnedpasswords.com/range/" + hex.slice(0, 5), {
      headers: { "Add-Padding": "true" },
      credentials: "omit",
      cache: "no-store",
      referrerPolicy: "no-referrer",
      redirect: "error",
      signal: controller.signal,
    });
    if (!response.ok || !response.body) throw Error();
    const reader = response.body.getReader(),
      decoder = new TextDecoder();
    let data = "";
    try {
      while (true) {
        const part = await reader.read();
        if (part.done) break;
        data += decoder.decode(part.value, { stream: true });
        if (data.length > 1024 * 1024) throw Error();
      }
    } finally {
      await reader.cancel().catch(() => {});
    }
    const rows = data.trim().toUpperCase().split(/\r?\n/);
    if (!rows.length || rows.some((s) => !/^[A-F0-9]{35}:\d+$/.test(s))) throw Error();
    return rows.some((s) => s.slice(0, 35) === hex.slice(5) && Number(s.slice(36)) > 0);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
  }
}

export function weakPassword(password: string) {
  const normalized = password.normalize("NFKC").toLowerCase();
  return (
    [...password].length < 12 ||
    /^(.{1,8})\1+$/su.test(normalized) ||
    /^(?:password|qwerty|qwertyuiop|letmein|admin|welcome|пароль|йцукен|1234567890)[\d\W_]*$/iu.test(
      normalized,
    )
  );
}
export async function checkPasswords(
  rows: CheckInput[],
  online: boolean,
  signal: AbortSignal,
  onProgress: (done: number, total: number) => void = () => {},
): Promise<CheckResult> {
  const counts = new Map<string, number>(),
    results = new Map<string, boolean | null>();
  for (const { password: p } of rows) counts.set(p, (counts.get(p) || 0) + 1);
  try {
    let unavailable = 0;
    if (online) {
      const tasks = [...counts.keys()];
      const worker = async () => {
        while (tasks.length) {
          signal.throwIfAborted();
          const value = tasks.pop()!;
          try {
            results.set(value, await inBreachList(value, signal));
          } catch {
            signal.throwIfAborted();
            unavailable += counts.get(value)!;
            results.set(value, null);
          }
          onProgress(results.size, counts.size);
        }
      };
      await Promise.all([worker(), worker(), worker()]);
    }
    const issues = rows
      .map(({ id, password }) => ({
        id,
        weak: weakPassword(password),
        repeated: counts.get(password)! > 1,
        exposed: results.get(password) ?? null,
      }))
      .filter((f) => f.weak || f.repeated || f.exposed);
    return { total: rows.length, issues, unavailable, online };
  } finally {
    counts.clear();
    results.clear();
  }
}
