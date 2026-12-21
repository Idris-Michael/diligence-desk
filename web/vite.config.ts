import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API runs on the host (it shells out to `claude -p`); the dev server proxies to it.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5179,
    proxy: { "/api": process.env.DDESK_API ?? "http://127.0.0.1:8089" },
  },
});
