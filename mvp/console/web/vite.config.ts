/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` proxies /api to the console backend (default http://localhost:8090,
// override with CONSOLE_API=http://host:port).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  return {
    plugins: [react()],
    server: {
      port: 5180,
      proxy: { "/api": env.CONSOLE_API || "http://localhost:8090" },
    },
    build: { outDir: "dist", emptyOutDir: true },
    test: {
      environment: "jsdom",
      // page tests render the whole app (React Flow included); under a full parallel run the
      // first one in a file can pass 5 s on a slow machine
      testTimeout: 15000,
      include: ["src/**/*.test.{ts,tsx}"],
    },
  };
});
