import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxy keeps browser code origin-relative (/api/v1/...), so the
// app also works behind the preview proxy host without CORS changes.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5180,
    strictPort: true,
    allowedHosts: true,
    proxy: {
      "/api": {
        target: process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: "0.0.0.0",
    port: 5180,
    allowedHosts: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/tests/setup.ts"],
    globals: true,
  },
});
