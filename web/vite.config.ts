import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type ProxyOptions } from "vite";

/** The few parts of Node's requests that are needed here. */
interface PageRequest {
  headers: { host?: string; origin?: string };
  socket: { localPort?: number };
}
interface PassedRequest {
  setHeader(name: string, value: string): void;
}
interface RequestEvents {
  on(
    event: "proxyReq" | "proxyReqWs",
    listener: (toSplice: PassedRequest, request: PageRequest) => void,
  ): void;
}

/**
 * Passes API calls from the development page to the Python server.
 *
 * The server accepts only its own address as Host and Origin. The page has the address
 * of Vite, so these two are changed here, but only if they are exactly that address. Any
 * other site keeps its own and is refused by the server, as without Vite. Do not replace
 * this with `changeOrigin` or `rewriteWsOrigin`: they would let every site in.
 */
function passToSplice(port: string): ProxyOptions {
  const splice = `127.0.0.1:${port}`;
  return {
    target: `http://${splice}`,
    ws: true,
    changeOrigin: false,
    configure(proxy) {
      const useAddressOfSplice = (
        toSplice: PassedRequest,
        request: PageRequest,
      ) => {
        // The port that Vite really got. It takes the next one if 5173 is not free.
        const vite = `127.0.0.1:${request.socket.localPort}`;
        if (request.headers.host === vite) {
          toSplice.setHeader("host", splice);
        }
        if (request.headers.origin === `http://${vite}`) {
          toSplice.setHeader("origin", `http://${splice}`);
        }
      };
      const events = proxy as unknown as RequestEvents;
      events.on("proxyReq", useAddressOfSplice);
      // WebSockets have their own event.
      events.on("proxyReqWs", useAddressOfSplice);
    },
  };
}

export default defineConfig(({ mode }) => {
  // For a server with another port: SPLICE_PORT=8081 make dev
  const port = loadEnv(mode, ".", "SPLICE_")["SPLICE_PORT"] ?? "8080";
  return {
    plugins: [react(), tailwindcss()],
    // The server allows only files of its own, so nothing may be written into the CSS.
    build: { assetsInlineLimit: 0 },
    server: {
      // The project rule: listen on this computer only.
      host: "127.0.0.1",
      // Other pages on this computer may not read from Vite either.
      cors: false,
      proxy: { "/api": passToSplice(port) },
    },
  };
});
