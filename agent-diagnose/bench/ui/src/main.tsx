import "@uipath/apollo-wind/fonts/font.css";
import "./app.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";

const dark = window.matchMedia("(prefers-color-scheme: dark)");
const theme = () => document.documentElement.classList.replace(dark.matches ? "future-light" : "future-dark", dark.matches ? "future-dark" : "future-light");
theme();
dark.addEventListener("change", theme);

createRoot(document.getElementById("root")!).render(<App />);
