import assert from "node:assert/strict";
import { wrapVaultKey, unwrapVaultKey } from "../master-key.js";
import { generateVaultKey, importVaultKey, encryptHistory, decryptHistory } from "../vault-crypto.js";

const text = generateVaultKey();
const vault = await importVaultKey(text);
const passphrase = "  Тестовая фраза 🔐  ";
const context = "web:https://local.example.test";
const record = await wrapVaultKey(text, passphrase, context);
const next = await wrapVaultKey(text, passphrase, context);
assert.equal(record.keyId, vault.keyId);
for (const field of ["salt", "nonce", "ciphertext"])
  assert.notEqual(record[field], next[field]);
for (const secret of [text, passphrase])
  assert.ok(!JSON.stringify(record).includes(secret));
for (const invalid of ["", " ".repeat(25), "x".repeat(11), "x".repeat(257), text, passphrase + "\ud800"])
  await assert.rejects(wrapVaultKey(text, invalid, context));

const restored = await unwrapVaultKey(JSON.parse(JSON.stringify(record)), passphrase, context);
assert.equal(restored.key.extractable, false);
await assert.rejects(crypto.subtle.exportKey("raw", restored.key));
const entry = [{value: "synthetic credential", set_at: 1234}];
const box = await encryptHistory(vault, crypto.randomUUID(), 1, entry);
assert.deepEqual(await decryptHistory(restored, box.id, 1, box), entry);
await assert.rejects(unwrapVaultKey(record, passphrase.trim(), context));
await assert.rejects(unwrapVaultKey(record, passphrase, "extension:test-profile"));
await assert.rejects(unwrapVaultKey({ ...record, v: 2 }, passphrase, context));
for (const field of ["keyId", "salt", "nonce", "ciphertext"]) {
  const value = record[field];
  const changed = (value[0] === "A" ? "B" : "A") + value.slice(1);
  await assert.rejects(unwrapVaultKey({ ...record, [field]: changed }, passphrase, context));
  await assert.rejects(unwrapVaultKey({ ...record, [field]: value + "=" }, passphrase, context));
}
console.log("PASS local key wrapping, exact Unicode input, non-extractability, context binding and tampering");
