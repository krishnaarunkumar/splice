import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The server allows only files of its own, so nothing may be written into the CSS.
  build: { assetsInlineLimit: 0 },
  // The project rule: listen on this computer only.
  server: { host: "127.0.0.1" },
});
