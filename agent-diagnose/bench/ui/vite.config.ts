import react from "@vitejs/plugin-react";
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { connect } from "node:net";
import { homedir } from "node:os";
import { defineConfig } from "vitest/config";

const api = "http://127.0.0.1:47700";
// The bench server's key, so the dev page can start and stop comparisons like the real one.
const keyFile = `${homedir()}/.config/agent-bench/ui-key`;
const key = existsSync(keyFile) ? readFileSync(keyFile, "utf8").trim() : "";

// Starts the bench server for `npm run dev` unless one is already on 47700, and stops it on exit.
function benchServer() {
  return {
    name: "bench-server",
    apply: "serve" as const,
    configureServer() {
      const probe = connect(47700, "127.0.0.1");
      probe.on("connect", () => probe.destroy());
      probe.on("error", () => {
        const child = spawn("python3", ["diagnose.py", "bench", "--no-open"], { cwd: `${import.meta.dirname}/../..`, stdio: "inherit" });
        const stop = () => child.kill("SIGINT");
        process.on("exit", stop);
        process.on("SIGINT", () => { stop(); process.exit(); });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), benchServer()],
  server: { open: key ? `/#key=${key}` : true, proxy: { "/api": api, "/files": api } },
  test: { environment: "jsdom", setupFiles: ["./src/setup-tests.ts"] },
});
