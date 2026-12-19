import { createHash } from "node:crypto";
import { defineConfig } from "vite";

const policy = [
  "default-src 'self'",
  "script-src 'self'",
  "script-src-attr 'none'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "connect-src 'self' https://api.pwnedpasswords.com/range/",
  "frame-src 'none'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
].join("; ");

export default defineConfig({
  plugins: [
    {
      name: "twin-build-integrity",
      apply: "build",
      enforce: "post",
      transformIndexHtml(html, context) {
        // Keep the content policy in the document as well as in the HTTP response.
        const guarded = html.replace(
          '<meta charset="utf-8" />',
          '<meta charset="utf-8" />\n    <meta http-equiv="Content-Security-Policy" content="' +
            policy +
            '" />',
        );
        if (guarded === html) throw new Error("Missing early document policy");
        let scripts = 0;
        const result = guarded.replace(
          /(<(?:script|link)\b[^>]*?)(?:src|href)="\/(assets\/[^"]+\.(?:js|css))"/g,
          (tag, start, file) => {
            const output = context.bundle?.[file];
            if (!output) throw new Error("Missing build asset " + file);
            if (start.startsWith("<script")) scripts++;
            const bytes = output.type === "chunk" ? output.code : output.source;
            return (
              tag +
              ' integrity="sha384-' +
              createHash("sha384").update(bytes).digest("base64") +
              '"'
            );
          },
        );
        if (!scripts) throw new Error("Missing script integrity");
        return result;
      },
    },
  ],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
