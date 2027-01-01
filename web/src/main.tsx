import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App.tsx";
import "./index.css";
import { startLive } from "./live.ts";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("index.html has no #root element");
}

startLive();

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
