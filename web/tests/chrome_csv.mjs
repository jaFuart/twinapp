import assert from "node:assert/strict";
import { parseChromeCsv } from "../src/chrome-csv.ts";

const header = "name,url,username,password,note";
const csv = [
  "\uFEFF" + header,
  '"Вход, ""работа""",https://ExAmple.COM:443/login?token=private#extra, User ," аб,в""г ","заметка',
  'с переносом"',
  "",
  "   ",
  ',http://example.com:8080/a,,abc,""',
  '"Магазин",https://пример.рф,Вася,"первая строка',
  'вторая",',
].join("\r\n");
const rows = parseChromeCsv(csv);
assert.deepEqual(rows, [
  {
    row: 2,
    name: 'Вход, "работа"',
    origin: "https://example.com",
    username: " User ",
    password: ' аб,в"г ',
  },
  {
    row: 6,
    name: "",
    origin: "http://example.com:8080",
    username: "",
    password: "abc",
  },
  {
    row: 7,
    name: "Магазин",
    origin: "https://xn--e1afmkfd.xn--p1ai",
    username: "Вася",
    password: "первая строка\r\nвторая",
  },
]);

const reordered = parseChromeCsv(
  'PASSWORD,unknown, URL ,Username\r"p""",ignored,https://shop.example/login\r',
);
assert.deepEqual(reordered, [
  {
    row: 2,
    name: "",
    origin: "https://shop.example",
    username: "",
    password: 'p"',
  },
]);
assert.deepEqual(parseChromeCsv(header + "\n\n"), []);

function data(url, user = "User", pass = "FakePassword") {
  return parseChromeCsv(`url,username,password\n${url},${user},${pass}`)[0];
}
for (const url of [
  "https://user:pass@example.com/login",
  "https://@example.com",
  "android://app.helper",
  "https:site.example",
  "https:///site.example",
  "chrome://settings/test",
  "https://ex\tam.ple/",
  "https://shop.example:65536",
  "ftp://shop.example",
  "shop.example",
  "https://shop.example:0",
  "http://localhost:5173",
  "http://127.0.0.1",
  "https://[::1]:8080",
  "http://bad_label.example.com",
]) {
  const row = data(url);
  assert.ok(row.issue);
  assert.equal(row.origin, "");
  assert.equal(row.password, "");
  assert.ok(!JSON.stringify(row).includes("FakePassword"));
}
assert.equal(data("https://shop.example").origin, "https://shop.example");
assert.equal(
  data("https://shop.Example.:443/path").origin,
  "https://shop.example",
);
assert.equal(
  data("http://shop.localhost:8091/login").origin,
  "http://shop.localhost:8091",
);
assert.equal(
  data("HTTP://shop.example:80/login/?token=a#b").origin,
  "http://shop.example",
);
assert.equal(data("https://shop.example", "", "  ").password, "  ");
assert.ok(data("https://shop.example", "name", "").issue);
assert.ok(!data("https://shop.example", "🚀".repeat(254)).issue);
assert.ok(data("https://shop.example", "🚀".repeat(255)).issue);
assert.ok(!data("https://shop.example", "", "🚀".repeat(1024)).issue);
assert.ok(data("https://shop.example", "", "🚀".repeat(1025)).issue);
assert.ok(data("https://shop.example", "bad\u0000login").issue);
assert.ok(data("https://shop.example", "", "bad\ud800password").issue);
assert.ok(data("https://shop.example", "bad\udfffname").issue);
assert.ok(data("https://shop.example", "", "bad\u0000password").issue);
const mixed = parseChromeCsv(
  header +
    "\nfoo,https://shop.example,name,pword,,extra\nname,https://shop.example,User,pword",
);
assert.equal(mixed[0].username, "");
assert.ok(mixed[0].issue);
assert.equal(mixed[1].issue, undefined);
assert.equal(
  parseChromeCsv(
    header + "\n" + "🚀".repeat(81) + ",https://shop.example,User,pw,",
  )[0].name,
  "🚀".repeat(80),
);
const title = "x" + "🚀".repeat(79);
assert.equal(
  parseChromeCsv(header + "\n" + title + "🚀x,https://shop.example,User,pw,")[0]
    .name,
  title,
);

for (const [bad, diagnostic] of [
  ["\uFEFF\r\n", /пуст/],
  ["url,password\na,b", /username/],
  ["url,username,password,USERname\na,b,c,d", /повторяется/],
  [header + '\r\n"secret', /Строка 2.*кавычка/],
  [header + '\r\n"ignore"x,https://example.org,secret,p', /Строка 2.*кавычки/],
  [header + '\r\nse"cret,https://example.org,secret,p', /Строка 2.*кавычка/],
]) {
  assert.throws(
    () => parseChromeCsv(bad),
    (error) =>
      diagnostic.test(error.message) && !error.message.includes("secret"),
  );
}
const sample = "\nhttps://shop.example,name,p";
assert.equal(
  parseChromeCsv("url,username,password" + sample.repeat(3000)).length,
  3000,
);
assert.throws(
  () => parseChromeCsv("url,username,password" + sample.repeat(3001)),
  /3000/,
);
assert.throws(() => parseChromeCsv("я".repeat(4 * 1024 * 1024 + 1)), /8 МиБ/);
console.log(
  "PASS Chrome CSV parsing, exact credentials, multiline row numbers, safe diagnostics and import limits",
);


for (const [user, secret] of [["a".repeat(90), "Test-secret"], ["tester", "B".repeat(120)]]) {
  const confidential = user.length > 80 ? user : secret;
  const [entry] = parseChromeCsv(header + "\n" + [confidential, "https://shop.example/login", user, secret, ""].join(","));
  assert.equal(entry.name, "shop.example");
  assert.ok(!entry.name.includes(confidential.slice(0, 80)));
}
