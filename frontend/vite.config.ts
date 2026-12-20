import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    // Serve KaTeX fonts from the same origin even when CSP blocks data: URLs.
    assetsInlineLimit: (filePath) => {
      if (filePath.includes("/katex/dist/fonts/")) return false;
    },
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    allowedHosts: true,
    watch: {
      usePolling: true,
    },
    proxy: {
      "/api": {
        target: process.env.VITE_API_PROXY_TARGET ?? "http://api-cpu:8000",
        changeOrigin: true,
      },
    },
  },
});
