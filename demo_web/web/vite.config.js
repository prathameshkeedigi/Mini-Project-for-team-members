import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run build` -> dist/, served by backend/server.py on port 8000 (one address for the demo).
// `npm run dev` (port 5173) forwards /api, including the WebSocket, to that server.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", ws: true } } },
});
