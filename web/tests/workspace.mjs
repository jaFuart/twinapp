import assert from "node:assert/strict";
import { test } from "node:test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { generateVaultKey, importVaultKey } from "../../extension/vault-crypto.js";

const { outputFiles } = await build({
  bundle: true,
  platform: "browser",
  format: "esm",
  write: false,
  target: "es2022",
  stdin: {
    resolveDir: fileURLToPath(new URL("../src/", import.meta.url)),
    contents: [
      "data",
      "iris/schedule",
      "iris/activity",
      "authenticator",
      "security-check",
      "private-vault",
    ]
      .map((entry) => 'export * from "./' + entry + '";')
      .join("\n"),
  },
});
const {
  blank,
  deliveryLabel,
  normalizeMessage,
  packProfile,
  unpackProfile,
  validateExtras,
  checkPasswords,
  parseTotp,
  siteTotp,
  inBreachList,
  localDay,
  iso,
  monthly,
  nextDue,
  upcoming,
  stream,
  fits,
} = await import(
  "data:text/javascript;base64," + Buffer.from(outputFiles[0].contents).toString("base64")
);

const day = (v) => Date.parse(v) / 86400000;
const renewal = {
  id: "r",
  name: "Тест",
  active: true,
  notice_days: 3,
  interval: "month",
  first_date: "2024-01-31",
  amount_minor: 9999,
};
test("renewals keep their anchor on short months and leap years", () => {
  assert.equal(iso(nextDue(renewal, day("2024-02-01"))), "2024-02-29");
  assert.equal(iso(nextDue(renewal, day("2024-03-01"))), "2024-03-31");
  assert.equal(
    iso(nextDue({ ...renewal, interval: "quarter" }, day("2024-04-04"))),
    "2024-04-30",
  );
  const leap = { ...renewal, first_date: "2024-02-29", interval: "year" };
  assert.equal(iso(nextDue(leap, day("2025-02-01"))), "2025-02-28");
  assert.equal(iso(nextDue(leap, day("2028-02-01"))), "2028-02-29");
  assert.equal(nextDue({ ...renewal, interval: "once" }, day("2024-02-01")), undefined);
  assert.equal(iso(localDay(new Date(2025, 2, 30, 0, 1))), "2025-03-30");
});
test("monthly expenses use integer kopecks, include five weekly dates, and skip paused charges", () => {
  const weekly = { ...renewal, interval: "week", first_date: "2024-03-01", amount_minor: 15 };
  const items = [weekly, renewal, { ...renewal, active: false }];
  const march = monthly(items, day("2024-02-13"), 1);
  assert.deepEqual(
    march.charges.map((c) => iso(c.due)),
    ["2024-03-01", "2024-03-08", "2024-03-15", "2024-03-22", "2024-03-29", "2024-03-31"],
  );
  assert.equal(march.total, 10074);
  assert.equal(upcoming([renewal], day("2024-02-25")).length, 0);
  assert.equal(upcoming([renewal], day("2024-02-26")).length, 1);
  assert.equal(upcoming([renewal], day("2024-02-29")).length, 1);
});
test("timeline never exposes quarantined and unknown senders as verification codes", () => {
  const message = {
    id: "m",
    identity_id: "c",
    direction: "inbound",
    subject: "Код подтверждения: 012345",
    body_text: "",
    created_at: 11,
    read: false,
    state: "inbox",
  };
  const space = {
    identities: [{ id: "c", created_at: 1, email_alias: { address: "mask@example.org" } }],
    messages: [message],
    activity: ["call", "sms"].map((kind, i) => ({
      id: kind,
      kind,
      lab: true,
      identity_id: "c",
      created_at: 20 + i,
      direction: "in",
      number: "100",
      state: "missed",
      text: "Код: 345676",
    })),
  };
  const feed = stream(space, true);
  assert.deepEqual(
    feed.map((m) => m.id),
    ["sms", "call", "m", "created-c"],
  );
  assert.equal(feed.filter((m) => fits(m, "events")).length, 1);
  assert.equal(feed.filter((m) => fits(m, "unread")).length, 1);
  assert.equal(feed.filter((m) => fits(m, "call")).length, 1);
  assert.equal(fits(message, "codes"), true);
  for (const state of ["quarantine", "request"]) {
    for (const filter of ["codes", "unread", "inbox", "events", "sms", "call"])
      assert.equal(fits({ ...message, state }, filter), false);
    assert.equal(fits({ ...message, state }, state), true);
  }
  assert.equal(stream(space, false).length, 1);
  assert.equal(stream(space, true, true).length, 1);
});

function base32(ascii) {
  const bits = Array.from(Buffer.from(ascii), (n) => n.toString(2).padStart(8, "0")).join("");
  return bits
    .match(/.{1,5}/g)
    .map((group) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"[parseInt(group.padEnd(5, "0"), 2)])
    .join("");
}
test("site codes match all RFC 6238 Appendix B vectors and preserve leading zeros", async () => {
  const cases = [
    [59, "94287082", "46119246", "90693936"],
    [1111111109, "07081804", "68084774", "25091201"],
    [1111111111, "14050471", "67062674", "99943326"],
    [1234567890, "89005924", "91819424", "93441116"],
    [2000000000, "69279037", "90698825", "38618901"],
    [20000000000, "65353130", "77737706", "47863826"],
  ];
  for (const [pos, algorithm] of ["SHA1", "SHA256", "SHA512"].entries()) {
    const raw = base32("1234567890".repeat(7).slice(0, [20, 32, 64][pos]));
    const token = parseTotp(
      "otpauth://totp/App?secret=" + raw + "&digits=8&algorithm=" + algorithm,
    );
    for (const values of cases) {
      const answer = await siteTotp(token, values[0] * 1000);
      assert.equal(answer.code, values[pos + 1]);
      assert.equal(answer.valid_for_ms, (30 - (values[0] % 30)) * 1000);
    }
    assert.equal(
      (await siteTotp({ ...token, digits: 6 }, 59000)).code,
      cases[0][pos + 1].slice(-6),
    );
  }
});
test("invalid and ambiguous TOTP input is rejected", () => {
  const secret = "JBSWY3DPEHPK3PXP";
  for (const entry of [
    "ABC",
    "ABCD0",
    "otpauth://hotp/x?secret=" + secret,
    "https://totp/?secret=" + secret,
    ...["digits=9", "algorithm=md5", "secret=" + secret, "period=0", "period=301"].map(
      (x) => "otpauth://totp/test?secret=" + secret + "&" + x,
    ),
  ]) {
    assert.throws(() => parseTotp(entry));
  }
  assert.equal(parseTotp("jbsw y3dp ehpk 3pxp").key, secret);
});
test("private data is sealed independently, bound to the card, and empty fields stay empty", async () => {
  const key = await importVaultKey(generateVaultKey()),
    id = crypto.randomUUID(),
    alias = "alias@example.org";
  const fields = {
    note: "текст для теста",
    phone: "+7 (900) 000-00-00",
    last4: "0012",
    custom: [{ name: "Филиал", value: "Тестовый" }],
    totp: parseTotp("JBSWY3DPEHPK3PXP"),
  };
  const payload = await packProfile(key, id, 1, "my-private-login", alias, fields);
  const wire = { ...payload, version: 2 };
  for (const s of [
    "my-private-login",
    fields.note,
    fields.phone,
    fields.totp.key,
    fields.custom[0].name,
  ])
    assert.equal(JSON.stringify(payload).includes(s), false);
  assert.notEqual(wire.login_box.nonce, wire.fields_box.nonce);
  const opened = await unpackProfile(key, id, alias, wire);
  assert.equal(opened.username, "my-private-login");
  assert.deepEqual(opened.fields, fields);
  await assert.rejects(unpackProfile(key, id, alias, { ...wire, version: 1 }));
  await assert.rejects(unpackProfile(key, crypto.randomUUID(), alias, wire));
  await assert.rejects(unpackProfile(key, id, alias, { ...wire, fields_box: wire.login_box }));
  const empty = await packProfile(key, id, 2, alias, alias, blank());
  assert.equal(empty.login_box, null);
  assert.equal(empty.fields_box, null);
  assert.equal(empty.uses_alias, true);
  for (const bad of [
    { last4: "12345" },
    { phone: "words" },
    { custom: [{ name: "CVV", value: "123" }] },
    { custom: [{ name: "детали", value: "4111 1111 1111 1111" }] },
  ])
    assert.throws(() => validateExtras({ ...blank(), ...bad }));
});
test("password review is local by default, excludes secrets from results and deduplicates online checks", async (t) => {
  const unique = "example-A*B-#-2026-password";
  const hex = createHash("sha1").update(unique).digest("hex").toUpperCase();
  const rows = [
    { id: "one", password: unique },
    { id: "two", password: unique },
    { id: "three", password: "weak" },
  ];
  const ctrl = new AbortController();
  const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.match(url, /^https:\/\/api\.pwnedpasswords\.com\/range\/[A-F0-9]{5}$/);
    assert.equal(options.credentials, "omit");
    assert.equal(options.referrerPolicy, "no-referrer");
    assert.equal(options.redirect, "error");
    assert.equal(options.headers["Add-Padding"], "true");
    assert.equal(options.body, undefined);
    return new Response(
      url.endsWith(hex.slice(0, 5)) ? hex.slice(5) + ":23\r\n" : "0".repeat(35) + ":0\n",
    );
  });
  const result = await checkPasswords(rows, false, ctrl.signal);
  assert.equal(fetch.mock.callCount(), 0);
  assert.equal(result.issues.filter((f) => f.repeated).length, 2);
  assert.equal(result.issues.filter((f) => f.weak).length, 1);
  const online = await checkPasswords(rows, true, ctrl.signal);
  assert.equal(fetch.mock.callCount(), 2);
  assert.equal(online.issues.filter((f) => f.exposed).length, 2);
  assert.equal(online.unavailable, 0);
  assert.equal(JSON.stringify(online).includes(unique), false);
  fetch.mock.mockImplementation(async () => new Response(hex.slice(5) + ":0\n"));
  assert.equal(await inBreachList(unique, ctrl.signal), false);
  fetch.mock.mockImplementation(async () => new Response("unavailable"));
  assert.equal((await checkPasswords(rows, true, ctrl.signal)).unavailable, 3);
  ctrl.abort();
  await assert.rejects(checkPasswords(rows, true, ctrl.signal));
});


test("delivery failures, pending submission and provider acceptance remain distinguishable", () => {
  const reply = normalizeMessage({ direction: "out", state: "failed" });
  assert.equal(reply.direction, "outbound");
  assert.equal(deliveryLabel(reply.state), "Ошибка доставки");
  assert.equal(deliveryLabel("submitting"), "Отправляем");
  assert.equal(deliveryLabel("accepted_by_provider"), "Принято почтовым провайдером");
  assert.equal(deliveryLabel("unknown_after_submit"), "Результат уточняется");
});
