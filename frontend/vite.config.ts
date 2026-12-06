import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "./",
  server: {
    port: 5179,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const norm = id.replace(/\\/g, "/");
          if (norm.includes("node_modules/three") || norm.includes("@pixiv/three-vrm")) {
            return "three";
          }
          if (
            norm.includes("node_modules/mermaid") ||
            norm.includes("node_modules/cytoscape") ||
            norm.includes("node_modules/dagre") ||
            norm.includes("node_modules/d3")
          ) {
            return "mermaid";
          }
          if (
            norm.includes("node_modules/react/") ||
            norm.includes("node_modules/react-dom/") ||
            norm.includes("node_modules/scheduler/")
          ) {
            return "react-vendor";
          }
        },
      },
    },
  },
});
