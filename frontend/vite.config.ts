import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.PAYSTREAM_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  server: {
    port: 5173,
    // The API and the demo shop live on the FastAPI server.
    proxy: Object.fromEntries(
      ["/api", "/docs", "/openapi.json", "/checkout.html", "/health"].map((p) => [p, { target: api, ws: p === "/api" }]),
    ),
  },
  build: { outDir: "dist", sourcemap: false },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
