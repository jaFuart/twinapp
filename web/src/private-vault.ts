import { api } from "./data";
import { validateSettings, type Totp } from "./authenticator";
import {
  decryptHistory,
  encryptHistory,
  openField,
  sealField,
  type PasswordBox,
  type SecretBox,
  type VaultKey,
} from "../../extension/vault-crypto.js";

export type Extras = {
  note: string;
  phone: string;
  last4: string;
  custom: { name: string; value: string }[];
  totp: Totp | null;
};
export function blank(): Extras {
  return { note: "", phone: "", last4: "", custom: [], totp: null };
}
export type Wire = {
  version: number;
  username: string;
  has_totp: boolean;
  password_count: number;
  box: PasswordBox | null;
  login_box?: SecretBox;
  fields_box?: SecretBox;
  uses_alias?: boolean;
};
type Legacy = Wire & {
  id: string;
  address: string;
  card_version: number;
  note: string;
  legacy_totp: Totp | null;
};
export type Snapshot = {
  snapshot: string;
  remaining: number;
  items: (Pick<Wire, "box" | "login_box" | "version" | "uses_alias"> & {
    id: string;
    address: string;
    label: string;
    origin: string;
  })[];
};
export function privateIndex() {
  return api<Snapshot>("/vault/private/index", "POST", {});
}

export function validateExtras(data: Extras, migrating = false) {
  function text(s: unknown, max: number) {
    return typeof s === "string" && s.length <= max && !/[\u0000\ud800-\udfff]/u.test(s);
  }
  if (
    !data ||
    !text(data.note, 3000) ||
    !text(data.phone, 30) ||
    !/^(\+?[0-9 ()-]{4,30})?$/.test(data.phone) ||
    (data.phone !== "" && !/^[0-9]{4,15}$/.test(data.phone.replace(/\D/g, ""))) ||
    !text(data.last4, 4) ||
    !/^([0-9]{4})?$/.test(data.last4) ||
    !Array.isArray(data.custom) ||
    data.custom.length > 12 ||
    data.custom.some((f) => !text(f.name, 50) || !f.name.trim() || !text(f.value, 512))
  ) {
    throw new Error("Проверьте телефон, названия полей и последние четыре цифры карты.");
  }
  if (
    !migrating &&
    data.custom.some(
      (f) =>
        /(?:cvv|cvc|код безопасности карты|номер карты|pin[- ]?код)/i.test(f.name) ||
        /^(?:\d[ -]*){13,19}$/.test(f.value.trim()),
    )
  ) {
    throw new Error(
      "Не сохраняйте номер карты, PIN и код безопасности. Для карты доступны только последние четыре цифры.",
    );
  }
  if (data.totp) validateSettings(data.totp);
}

export async function unpackProfile(key: VaultKey, id: string, alias: string, row: Wire) {
  if (
    (row.login_box && row.login_box.version > row.version) ||
    (row.fields_box && row.fields_box.version > row.version)
  )
    throw new Error("Проверьте версию хранилища.");
  const username = row.login_box
    ? await openField(key, id, "login", row.login_box)
    : row.uses_alias
      ? alias
      : row.username || "";
  const fields: Extras = row.fields_box
    ? JSON.parse(await openField(key, id, "fields", row.fields_box))
    : blank();
  validateExtras(fields, true);
  return { ...row, username, fields, has_totp: !!fields.totp };
}

export async function packProfile(
  key: VaultKey,
  id: string,
  version: number,
  username: string,
  alias: string,
  fields: Extras,
  migrating = false,
) {
  validateExtras(fields, migrating);
  const uses_alias = !!username && username === alias;
  const login_box =
    username && !uses_alias ? await sealField(key, id, version + 1, "login", username) : null;
  const text = JSON.stringify(fields);
  const fields_box =
    fields.note || fields.phone || fields.last4 || fields.custom.length || fields.totp
      ? await sealField(key, id, version + 1, "fields", text)
      : null;
  if (
    (login_box && (await openField(key, id, "login", login_box)) !== username) ||
    (fields_box && (await openField(key, id, "fields", fields_box)) !== text)
  )
    throw new Error("Не удалось проверить сохранение полей.");
  return { version, uses_alias, login_box, fields_box };
}

export async function upgradePrivate(key: VaultKey, valid: () => boolean) {
  const result = await api<{ key_id: string; ready: boolean; items: Legacy[] }>(
    "/vault/private/prepare",
    "POST",
    {},
  );
  if (result.key_id !== key.keyId || !valid()) throw new Error("Откройте хранилище заново.");
  if (result.ready) return;
  const items = [];
  for (const entry of result.items) {
    if (!valid()) throw new Error("Перенос прерван.");
    const { id, version, box, address, card_version } = entry;
    const profile = await unpackProfile(key, id, address, entry);
    const fields = {
      ...profile.fields,
      note: entry.note || profile.fields.note,
      totp: entry.legacy_totp || profile.fields.totp,
    };
    const history = await decryptHistory(key, id, version, box);
    const fresh = history.length ? await encryptHistory(key, id, version + 1, history) : null;
    if (
      fresh &&
      JSON.stringify(await decryptHistory(key, id, version + 1, fresh)) !==
        JSON.stringify(history)
    )
      throw new Error("Не удалось проверить историю паролей.");
    items.push({
      id,
      card_version,
      box: fresh,
      ...(await packProfile(key, id, version, profile.username, address, fields, true)),
    });
  }
  if (!valid()) throw new Error("Перенос прерван.");
  await api("/vault/private/upgrade", "POST", { key_id: key.keyId, items });
  window.dispatchEvent(new Event("twin-private-upgrade"));
}
