#!/usr/bin/env node

// Runs the project's virtualenv Python, which has a different path on Windows than on macOS and Linux.

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

export const PYTHON = path.join(
  REPO_ROOT,
  ".venv313",
  ...(process.platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]),
);

export function requirePython() {
  if (!existsSync(PYTHON)) {
    console.error(`Python environment not found at ${PYTHON}. Follow "Local development" in README.md to create it.`);
    process.exit(1);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  requirePython();
  const child = spawn(PYTHON, process.argv.slice(2), { stdio: "inherit" });
  // Ctrl+C reaches the child too, so wait for it to shut down cleanly.
  process.on("SIGINT", () => {});
  process.on("SIGTERM", () => child.kill("SIGTERM"));
  child.on("exit", (code) => process.exit(code ?? 1));
}
