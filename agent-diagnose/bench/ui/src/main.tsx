import "@uipath/apollo-wind/fonts/font.css";
import "./app.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { api } from "./api";

const dark = window.matchMedia("(prefers-color-scheme: dark)");
const theme = () => document.documentElement.classList.replace(dark.matches ? "future-light" : "future-dark", dark.matches ? "future-dark" : "future-light");
theme();
dark.addEventListener("change", theme);

// Without a valid key the App's own requests show how to get one.
const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");
void api.session().catch(() => {}).finally(() => createRoot(root).render(<App />));
