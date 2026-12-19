import assert from "node:assert/strict";
import {
  importVaultKey,
  generateVaultKey,
  sealField,
  openField,
  readLogin,
} from "../vault-crypto.js";

const key = await importVaultKey("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8");
const id = "12345678-9012-4123-8111-234567890123";
const login = "мария-🛡";
const android = {
  id,
  key_id: key.keyId,
  version: 3,
  nonce: "abcDEFghIjKlMNop",
  ciphertext: "4X-Xhn_bozYsuhqnW0BIGyu62hYmfZ-JTSidyF5xRQ",
};
assert.equal(await readLogin(key, id, { login_box: android, login: "untrusted" }), login);
assert.equal(await readLogin(key, id, { login: "mask@example.org" }), "mask@example.org");
const box = await sealField(key, id, 3, "login", login);
assert.equal(await openField(key, id, "login", box), login);
assert.notEqual((await sealField(key, id, 3, "login", login)).nonce, box.nonce);
for (const edit of [
  { id: crypto.randomUUID() },
  { version: 4 },
  { nonce: android.nonce },
  { ciphertext: "bA" },
]) {
  const change = { ...box, ...edit };
  await assert.rejects(readLogin(key, change.id, { login_box: change, login }));
}
await assert.rejects(openField(key, id, "fields", box));
await assert.rejects(openField(await importVaultKey(generateVaultKey()), id, "login", box));
await assert.rejects(sealField(key, id, 0, "login", login));
await assert.rejects(sealField(key, id, 2, "fields", ""));
await assert.rejects(readLogin(key, id, { login: "a".repeat(255) }));
