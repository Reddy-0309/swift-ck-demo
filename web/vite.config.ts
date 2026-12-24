import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { defineConfig } from "vitest/config";

/** Writes the service worker with the names of this build, so a phone can keep the whole app. */
function serviceWorker() {
  return {
    name: "swift-service-worker",
    apply: "build" as const,
    closeBundle() {
      const at = (path: string) => fileURLToPath(new URL(path, import.meta.url));
      const files = readdirSync(at("./dist/assets")).map((f) => `/assets/${f}`);
      // Every screen, but no fonts for languages that this phone does not use, and no video player.
      const core = files.filter((f) => /\.(js|css)$/.test(f) && !f.includes("/VideoPlayer-"));
      const build = createHash("sha256").update(files.join()).update(readFileSync(at("./dist/index.html"))).digest("hex").slice(0, 12);
      const code = readFileSync(at("./src/sw.js"), "utf8")
        .replace("__BUILD__", build)
        .replace("__FILES__", JSON.stringify([...files, "/icon.svg"]))
        .replace("__CORE__", JSON.stringify([...core, "/icon.svg"]));
      writeFileSync(at("./dist/sw.js"), code);
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), serviceWorker()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // Never inline assets: the Content-Security-Policy allows fonts and images from our origin only.
  build: { target: "es2022", assetsInlineLimit: 0, sourcemap: false },
  server: { port: 8080, proxy: { "/api": "http://127.0.0.1:8000" } },
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "https://app.test/" } },
    setupFiles: ["src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
