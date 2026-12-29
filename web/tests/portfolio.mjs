import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const { outputFiles } = await build({
  bundle: true,
  write: false,
  format: "esm",
  stdin: {
    resolveDir: fileURLToPath(new URL("../src/", import.meta.url)),
    contents: [
      'export { initialView, offline, tokenLink } from "./iris/navigation";',
      'export { api, localSpace } from "./data";',
    ].join("\n"),
  },
});

for (const protocol of ["https:", "file:"]) {
  test(protocol + " preview starts on the public landing and keeps private routes offline", async () => {
    globalThis.location = { protocol, hostname: "demo.example", hash: "", search: "" };
    globalThis.document = {
      documentElement: { dataset: protocol === "https:" ? { preview: "demo" } : {} },
    };
    let requests = 0;
    globalThis.fetch = () => { requests++; throw new Error("No network in the demo"); };
    const source = Buffer.from(outputFiles[0].contents).toString("base64");
    const app = await import("data:text/javascript;base64," + source + "#" + protocol);
    assert.ok(app.offline);
    assert.deepEqual(app.initialView(), { kind: "site", path: "site" });
    for (const [hash, page] of [
      ["#signup", "home"], ["#login", "home"], ["#app/parking", "home"],
      ["#app/cards", "cards"], ["#/contacts", "cards"], ["#demo/inbox/intro-1", "inbox"],
      ["#app/pay", "pay"], ["#demo/watch", "watch"],
    ]) {
      location.hash = hash;
      assert.deepEqual(app.initialView(), { kind: "demo", page });
    }
    location.search = "?action=reset&token=example";
    location.hash = "";
    assert.equal(app.tokenLink(), null);
    assert.deepEqual(app.initialView(), { kind: "site", path: "site" });
    await assert.rejects(app.api("/me"), /деморежим/);
    assert.equal(requests, 0);
    globalThis.sessionStorage = { getItem: () => "{" };
    assert.ok(app.localSpace().identities.length > 0);
    globalThis.sessionStorage = { getItem: () => { throw new Error("Storage disabled"); } };
    assert.ok(app.localSpace().messages.length > 0);
  });
}
