import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the API runs separately (policytrail serve, port 8000).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    outDir: "../src/policytrail/api/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes("node_modules/three/")) return "three";
          if (id.includes("@react-three")) return "r3f";
          return undefined;
        },
      },
    },
  },
});
