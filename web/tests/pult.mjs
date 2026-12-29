import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const { outputFiles } = await build({
  bundle: true,
  platform: "browser",
  format: "esm",
  write: false,
  target: "es2022",
  stdin: {
    resolveDir: fileURLToPath(new URL("../src/", import.meta.url)),
    contents: [
      'export {demoSpace} from "./data";',
      'export {getFolder,examples} from "./pult/demo";',
      'export {verificationCode} from "./mail-code";',
      'export {monthly,localDay} from "./iris/schedule";',
      'export {parseView} from "./iris/navigation";',
    ].join("\n"),
  },
});
globalThis.location = { protocol: "https:", hostname: "app.example", search: "", hash: "" };
globalThis.document = { documentElement: { dataset: {} } };
globalThis.fetch = () => { throw Error("The demo should never request the account API"); };
const {demoSpace, getFolder, examples, verificationCode, monthly, localDay, parseView} = await import(
  "data:text/javascript;base64," + Buffer.from(outputFiles[0].contents).toString("base64")
);
function preview() {
  const panel = {
    space: demoSpace(),
    current: 0,
    select(index) { panel.current = index; },
    inTrash: () => false,
    update(updater) { panel.space = updater(panel.space); },
  };
  return () => getFolder(panel);
}

test("all three dial positions use the matching inbox code, alias and renewal", () => {
  const read = preview();
  for (const [index, site] of examples.entries()) {
    read().select(index);
    const f = read();
    assert.equal(f.domain, site.domain);
    assert.equal(f.email, site.mask + "@twin.example");
    assert.equal(f.letter.identity_id, f.ref);
    assert.equal(verificationCode(f.letter.subject, f.letter.body_text), f.code);
    assert.equal(f.row.identity_id, f.ref);
    assert.ok(f.noticeOn);
  }
  assert.equal(monthly(demoSpace().reminders, localDay(), 0).total, 89700);
});

test("actions in one preview cannot affect another preview or the original data", () => {
  const read = preview(), other = preview();
  const original = read();
  assert.ok(original.repeated);
  original.toggle();
  original.notice(7);
  original.changeSample();
  original.markRead();
  const changed = read();
  assert.equal(changed.enabled, false);
  assert.equal(changed.row.notice_days, 7);
  assert.equal(changed.letter.read, true);
  assert.equal(changed.repeated, undefined);
  assert.notEqual(changed.secret, original.secret);
  for (const previous of [original,other()]) {
    assert.equal(previous.row.notice_days, 2);
    assert.equal(previous.enabled, true);
    assert.equal(previous.letter.read, false);
    assert.ok(previous.repeated);
  }
  read().select(1);
  assert.equal(read().repeated, undefined);
  assert.equal(read().enabled, true);
});

test("a trashed demo card disables the controls without writing data", () => {
  const f = getFolder({
    space: demoSpace(), current: 0, select() {}, inTrash: () => true,
    update() { assert.fail("A trashed card must stay unchanged"); },
  });
  assert.equal(f.available, false);
  assert.equal(f.enabled, false);
  f.toggle();
  f.markRead();
  f.notice(3);
  f.changeSample();
});

test("demo detail links, private routes, legacy entry and parking remain distinct", () => {
  for (const [hash, view] of [
    ["#demo/inbox/intro-4", { kind: "demo", page: "inbox" }],
    ["#demo/cards/vault-0", { kind: "demo", page: "cards" }],
    ["#demo/cards/mail-11", { kind: "demo", page: "cards" }],
    ["#app/parking", { kind: "app", page: "parking" }],
    ["#app/watch", { kind: "app", page: "watch" }],
    ["#app/pay", { kind: "app", page: "pay" }],
    ["#/contacts", { kind: "app", page: "cards" }],
    ["#login", { kind: "auth", mode: "login" }],
    ["#signup", { kind: "auth", mode: "register" }],
  ]) {
    location.hash = hash;
    assert.deepEqual(parseView(), view);
  }
});
