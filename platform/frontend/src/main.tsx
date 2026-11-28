import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
// SATIM's site font (Open Sans), bundled with the app: no call to Google Fonts (data residency, CSP)
import "@fontsource/open-sans/latin-400.css";
import "@fontsource/open-sans/latin-600.css";
import "@fontsource/open-sans/latin-700.css";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
