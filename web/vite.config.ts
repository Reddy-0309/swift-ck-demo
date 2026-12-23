import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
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
