import { defineConfig } from "vite";

export default defineConfig({
  build: {
    outDir: "../static/builder",
    emptyOutDir: true,
    rollupOptions: {
      input: "builder.jsx",
      output: { entryFileNames: "builder.js", assetFileNames: "builder[extname]" },
    },
  },
});
