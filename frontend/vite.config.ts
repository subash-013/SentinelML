/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiPort = process.env.SENTINEL_API_PORT || "8765";
const apiBaseUrl = process.env.SENTINEL_API_BASE_URL || `http://127.0.0.1:${apiPort}`;
const uiHost = process.env.SENTINEL_UI_HOST || "127.0.0.1";
const uiPort = Number(process.env.SENTINEL_UI_PORT || 5173);
const listensOnAllInterfaces = uiHost === "0.0.0.0" || uiHost === "::";

const serverOptions = { host: uiHost, port: uiPort, strictPort: true, proxy: { "/api": apiBaseUrl } };

export default defineConfig({
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 1600,
    rollupOptions: {
      output: { manualChunks: (id: string) => (id.includes("plotly.js-basic-dist-min") ? "plotly" : undefined) },
    },
  },
  server: serverOptions,
  // When the UI is exposed on all interfaces the operator opted into network access, so any Host header is accepted.
  preview: { ...serverOptions, allowedHosts: listensOnAllInterfaces ? true : undefined },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test-setup.ts"] },
});
