import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Standalone preview: nothing here touches ehr/web. Fixed local port, no proxy, no network.
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 4312, strictPort: true },
  preview: { host: "127.0.0.1", port: 4312, strictPort: true },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
