import assert from "node:assert/strict";

const source = { tabId: 7, origin: "https://shop.example.test", documentKey: "checkout" };
const other = { tabId: 9, origin: "https://travel.example.test", documentKey: "booking" };
const account = "account-A";
const saved = { id: "card-A", address: "signup@alias.example.test" };
const mailCode = "048719";
const documents = new Map([[source.tabId, source], [other.tabId, other]]);
const storage = new Map();
const posts = [];
let activeTab = source.tabId;
let grant = true;
let afterStorageRead;

function listeners() {
  const callbacks = new Set();
  return {
    addListener: fn => callbacks.add(fn), removeListener: fn => callbacks.delete(fn),
    notify: value => { for (const fn of [...callbacks]) fn(value); }
  };
}
const closed = listeners();
globalThis.chrome = {
  runtime: {},
  storage: { session: {
    async get(key) {
      const result = storage.has(key) ? { [key]: structuredClone(storage.get(key)) } : {};
      const hook = afterStorageRead;
      afterStorageRead = undefined;
      hook?.();
      return result;
    },
    async set(entries) {
      assert.ok(!JSON.stringify(entries).includes(mailCode), "Code written to storage");
      for (const [key, value] of Object.entries(entries)) storage.set(key, structuredClone(value));
    },
    async getKeys() { return [...storage.keys()]; },
    async remove(keys) { for (const key of keys) storage.delete(key); }
  } },
  tabs: {
    onRemoved: closed,
    async sendMessage(tabId, msg, options) {
      assert.deepEqual(options, { frameId: 0 });
      assert.equal(msg.action, "registration-code-probe");
      const doc = documents.get(tabId);
      return { available: doc?.origin === msg.origin && doc.documentKey === msg.documentKey };
    },
    connect(tabId, options) {
      assert.deepEqual(options, { name: "ukrytie-registration-code-v1", frameId: 0 });
      const doc = documents.get(tabId);
      const port = {
        onMessage: listeners(), onDisconnect: listeners(),
        disconnect() { port.onDisconnect.notify(); },
        postMessage(msg) {
          posts.push({ tabId, ...msg });
          assert.equal(msg.origin, doc.origin);
          assert.equal(msg.documentKey, doc.documentKey);
          assert.ok(["prepare", "fill"].includes(msg.action));
          queueMicrotask(() => port.onMessage.notify({ state: msg.action === "prepare" ? "ready" : "filled" }));
        }
      };
      return port;
    }
  }
};
const { beginSignupMail, signupMailStep, fillSignupMail } = await import("../registration-mail.js");
let writes = Promise.resolve();
function accountWrite(fn) {
  const result = writes.then(fn);
  writes = result.catch(() => {});
  return result;
}
function start(target, owner, ticket, onRequest = async () => {}) {
  return beginSignupMail(target, owner, saved, async (path, body) => {
    assert.equal(path, "/credentials/registration-code/start");
    assert.deepEqual(body, { identity_id: saved.id });
    await onRequest();
    return { ticket, address: saved.address, expires_at: Math.floor(Date.now() / 1000) + 600 };
  }, accountWrite);
}
function current() {
  if (!grant || activeTab !== source.tabId || documents.get(source.tabId) !== source) throw Error("Context changed");
}
const activate = await start(source, account, "accepted");
assert.equal(await signupMailStep(source, account), null);
assert.ok(!JSON.stringify([...storage.values()]).includes("accepted"));
await activate(); // Registration form has acknowledged its fill.
const session = await signupMailStep(source, account);
assert.equal(session.ticket, "accepted");
const fill = lookup => fillSignupMail(source, session, async (path, body) => {
  assert.equal(path, "/credentials/registration-code");
  assert.deepEqual(body, { ticket: session.ticket });
  return lookup();
}, current);
assert.deepEqual(await fill(() => ({ state: "waiting" })), { state: "waiting", address: saved.address });
assert.deepEqual(posts.map(msg => msg.action), ["prepare"]);
assert.deepEqual(await fill(() => ({ state: "ready", code: mailCode })), { state: "filled", address: saved.address });
assert.deepEqual(posts.map(msg => msg.action), ["prepare", "prepare", "fill"]);
assert.deepEqual(posts.at(-1), { ...source, action: "fill", code: mailCode });

for (const [label, change] of [
  ["active tab while fetching mail", () => { activeTab = other.tabId; }],
  ["document while fetching mail", () => { documents.set(source.tabId, { ...source, documentKey: "replacement" }); }],
  ["grant while fetching mail", () => { grant = false; }],
  ["active tab during final storage read", () => { afterStorageRead = () => { activeTab = other.tabId; }; }]
]) {
  posts.length = 0;
  await assert.rejects(fill(() => {
    change();
    return { state: "ready", code: mailCode };
  }), /Context changed/, label);
  assert.deepEqual(posts.map(msg => msg.action), ["prepare"]);
  activeTab = source.tabId;
  grant = true;
  documents.set(source.tabId, source);
}
console.log("PASS delayed mail, popup and storage privacy, context changes before delivery");

assert.equal(await signupMailStep(other, account), null);
assert.equal(await signupMailStep(source, "account-B"), null);
assert.equal(await signupMailStep({ ...source, origin: other.origin }, account), null);
await (await start(other, account, "other-tab"))();
await (await start(source, "account-B", "other-account"))();
const pendingRequest = Promise.withResolvers();
const pendingReply = Promise.withResolvers();
const slow = start(source, account, "older", () => { pendingRequest.resolve(); return pendingReply.promise; });
await pendingRequest.promise;
await (await start(source, account, "newer"))();
pendingReply.resolve();
await assert.rejects((await slow)(), /Регистрация изменилась/);
assert.equal((await signupMailStep(source, account)).ticket, "newer");
assert.equal((await signupMailStep(other, account)).ticket, "other-tab");
assert.equal((await signupMailStep(source, "account-B")).ticket, "other-account");

const replaced = await signupMailStep(source, account);
posts.length = 0;
await assert.rejects(fillSignupMail(source, replaced, async () => {
  await (await start(source, account, "replacement"))();
  return { state: "ready", code: mailCode };
}, current), /Регистрация изменилась/);
assert.deepEqual(posts.map(msg => msg.action), ["prepare"]);
closed.notify(source.tabId);
await new Promise(setImmediate);
assert.equal(await signupMailStep(source, account), null);
assert.equal(await signupMailStep(source, "account-B"), null);
assert.equal((await signupMailStep(other, account)).ticket, "other-tab");
console.log("PASS post-fill ticket activation, stale attempts, tab, origin and account isolation");
