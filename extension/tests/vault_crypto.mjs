import assert from "node:assert/strict";
import {
  decryptHistory, encryptHistory, generateVaultKey, importVaultKey, updatePassword,
} from "../vault-crypto.js";

const id = crypto.randomUUID();
const key = generateVaultKey();
assert.match(key, /^[A-Za-z0-9_-]{43}$/);
const vault = await importVaultKey(key);
assert.equal(vault.key.extractable, false);
await assert.rejects(crypto.subtle.exportKey("raw", vault.key));
await assert.rejects(importVaultKey(key.slice(1)));

const history = [{ value: "Учебный пример 🔐", set_at: 1234 }];
const first = await encryptHistory(vault, id, 1, history);
const second = await encryptHistory(vault, id, 1, history);
assert.notEqual(first.nonce, second.nonce);
assert.notEqual(first.ciphertext, second.ciphertext);
assert.deepEqual(await decryptHistory(await importVaultKey(key), id, 1, first), history);

function changed(value) {
  return (value[0] === "A" ? "B" : "A") + value.slice(1);
}
// Change the expected id and version as well to exercise the GCM tag check.
for (const edit of [
  { id: crypto.randomUUID() },
  { version: 2 },
  { count: 2 },
  { nonce: changed(first.nonce) },
  { ciphertext: changed(first.ciphertext) },
]) {
  const box = { ...first, ...edit };
  await assert.rejects(decryptHistory(vault, box.id, box.version, box), /подлинность/);
}
await assert.rejects(decryptHistory(vault, id, 2, first));
const other = await importVaultKey(generateVaultKey());
await assert.rejects(decryptHistory(other, id, 1, first));
await assert.rejects(decryptHistory({ ...other, keyId: vault.keyId }, id, 1, first), /подлинность/);

let box = null;
for (let i = 0; i < 7; i++) {
  box = await updatePassword(vault, id, i, box, String(i));
}
assert.equal(await updatePassword(vault, id, 7, box, "6"), box);
const entries = await decryptHistory(vault, id, 7, box);
assert.deepEqual(entries.map(entry => entry.value), ["6", "5", "4", "3", "2"]);
console.log("PASS local encryption, non-extractable key, nonce, tampering, key mismatch and history limit");
