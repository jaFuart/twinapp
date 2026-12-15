import assert from "node:assert/strict";
import { registrationFlow } from "../registration-flow.js";
import { decryptHistory, generateVaultKey, importVaultKey, updatePassword } from "../vault-crypto.js";

const address = "demo@alias.example.test";
const password = "SyntheticOnly!TestPassword2026";
const id = crypto.randomUUID();
const rawKey = generateVaultKey();
const vault = await importVaultKey(rawKey);
const target = { tabId: 7, origin: "https://shop.example.test", documentKey: "test-document" };
const form = { available: true, minLength: 16, maxLength: 40 };
const statusPath = "/credentials/registration-status";
const registerPath = "/credentials/registration";
const fillPath = "/credentials/fill";

function listeners() {
  const callbacks = new Set();
  return {
    addListener: fn => callbacks.add(fn), removeListener: fn => callbacks.delete(fn),
    notify: value => { for (const fn of [...callbacks]) fn(value); }
  };
}

function fixture() {
  const test = {
    card: { state: "new" }, calls: [], messages: [], closed: 0, changed: false,
    failPrepare: false, failFill: false, loseResponse: false, moveAfterSave: false,
    savedLogin: address
  };
  globalThis.chrome = { runtime: {}, tabs: { connect(tab, scope) {
    assert.equal(tab, target.tabId);
    assert.deepEqual(scope, { name: "ukrytie-registration-v1", frameId: 0 });
    const port = {
      onMessage: listeners(), onDisconnect: listeners(),
      disconnect() { test.closed++; port.onDisconnect.notify(); },
      postMessage(msg) {
        assert.equal(msg.origin, target.origin);
        assert.equal(msg.documentKey, target.documentKey);
        test.messages.push(msg);
        if (msg.action === "prepare") {
          queueMicrotask(() => port.onMessage.notify({ state: test.failPrepare ? "unavailable" : "ready" }));
        } else {
          assert.equal(msg.action, "fill");
          queueMicrotask(() => test.failFill ? port.onDisconnect.notify() : port.onMessage.notify({ state: "filled" }));
        }
      }
    };
    return port;
  } } };
  const deps = {
    vault,
    async current() { if (test.changed) throw Error("Source tab changed"); },
    async remember() {},
    async beginMail() {
      return async () => { test.mailActive = true; };
    },
    async call(path, body) {
      test.calls.push(path);
      if (path === statusPath) {
        assert.equal(body, undefined);
        return { key_id: vault.keyId, version: test.card.box?.version || 0, ...test.card };
      }
      if (path === registerPath) {
        assert.deepEqual(Object.keys(body).sort(), ["box", "expected_id"]);
        assert.equal(body.expected_id, test.card.id || null);
        assert.ok(!JSON.stringify(body).includes(password) && !JSON.stringify(body).includes(rawKey));
        const history = await decryptHistory(vault, body.box.id, (test.card.version || 0) + 1, body.box);
        assert.equal(history[0].value, password);
        test.card = { state: "saved", id: body.box.id, address, box: body.box };
        test.changed = test.moveAfterSave;
        if (test.loseResponse) throw Error("Timed out after commit");
        return { status: "created", id: test.card.id, address };
      }
      assert.equal(path, fillPath);
      assert.deepEqual(body, { identity_id: test.card.id });
      return { login: test.savedLogin, box: test.card.box, address };
    }
  };
  test.run = async (action, data) => {
    const response = await registrationFlow({ ...target, action, ...data }, form, deps);
    assert.ok(!JSON.stringify(response).includes(password), "A popup response contained the fixture password");
    return response;
  };
  return test;
}

for (const failure of ["failFill", "moveAfterSave", "loseResponse"]) {
  const test = fixture();
  test[failure] = true;
  const result = await test.run("registration-apply", { expectedId: null, password });
  assert.equal(result.state, failure === "loseResponse" ? "stale" : "saved-only");
  assert.ok(!test.mailActive);
  assert.deepEqual(test.calls, [statusPath, registerPath]);
  assert.equal(test.closed, 1);
  test[failure] = test.changed = false;
  assert.equal((await test.run("registration-state")).state, "saved");
  const retry = await test.run("registration-reuse", { expectedId: test.card.id });
  assert.deepEqual(retry, { state: "filled", id: test.card.id, address, mailCodeAvailable: true });
  assert.ok(test.mailActive);
  assert.deepEqual(test.calls, [statusPath, registerPath, statusPath, statusPath, fillPath]);
  assert.equal(test.closed, 2);
  const [prepare, fill] = test.messages.slice(-2);
  assert.equal(prepare.password, password);
  assert.deepEqual(fill, { action: "fill", origin: target.origin, documentKey: target.documentKey, password, address });
}
console.log("PASS saved card recovery after navigation, lost form port and lost commit response");

{
  const test = fixture();
  test.failPrepare = true;
  assert.equal((await test.run("registration-apply", { expectedId: null, password })).state, "unavailable");
  assert.deepEqual(test.calls, [statusPath]);
  assert.deepEqual(test.messages.map(msg => msg.action), ["prepare"]);
  assert.equal(test.closed, 1);
}
{
  const test = fixture();
  test.card = { state: "empty", id, address };
  assert.equal((await test.run("registration-apply", { expectedId: "old-card", password })).state, "stale");
  assert.deepEqual(test.calls, [statusPath]);
  assert.deepEqual(test.messages, []);
}
{
  const test = fixture();
  test.card = { state: "saved", id, address, box: await updatePassword(vault, id, 0, null, password) };
  test.savedLogin = "another-user";
  assert.equal((await test.run("registration-reuse", { expectedId: id })).state, "stale");
  assert.deepEqual(test.calls, [statusPath, fillPath]);
  assert.deepEqual(test.messages, []);
}
console.log("PASS preflight before write, stale selection and mismatched saved account");

{
  const test = fixture();
  test.card = { state: "empty", id, address, version: 2 };
  assert.equal((await test.run("registration-apply", { expectedId: id, password })).state, "filled");
  assert.equal(test.card.id, id);
  assert.equal(test.card.box.version, 3);
  test.card.box.ciphertext = (test.card.box.ciphertext[0] === "A" ? "B" : "A") + test.card.box.ciphertext.slice(1);
  test.messages = [];
  await assert.rejects(test.run("registration-reuse", { expectedId: id }), /подлинность/);
  assert.deepEqual(test.messages, []);
}
console.log("PASS ciphertext-only writes, authenticated reuse and rejection before fill on tampering");
