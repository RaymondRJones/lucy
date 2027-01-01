#!/usr/bin/env node

// Runs the project's virtualenv Python, which has a different path on Windows than on macOS and Linux.
// A git worktree without its own environment uses the main checkout's, so each one does not need a separate install.

import { spawn } from "node:child_process";
import { existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const DEPENDENCY_FILES = ["apps/api/pyproject.toml", "apps/api/requirements-dev.lock"];

function pythonIn(root) {
  return path.join(root, ".venv313", ...(process.platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]));
}

/** Returns the main checkout's root when this is a git worktree, or null. */
function mainCheckout() {
  const gitFile = path.join(REPO_ROOT, ".git");
  if (!existsSync(gitFile) || !statSync(gitFile).isFile()) {
    return null;
  }
  const match = /^gitdir: (.+)[\\/]\.git[\\/]worktrees[\\/]/.exec(readFileSync(gitFile, "utf8"));
  return match ? path.resolve(REPO_ROOT, match[1]) : null;
}

function readDependencies(root) {
  return DEPENDENCY_FILES.map((file) => {
    const fullPath = path.join(root, file);
    // Git may check out the same file with different line endings.
    return existsSync(fullPath) ? readFileSync(fullPath, "utf8").replaceAll("\r\n", "\n") : "";
  }).join("\0");
}

const ownPython = pythonIn(REPO_ROOT);
const main = existsSync(ownPython) ? null : mainCheckout();
const canShare = main !== null && existsSync(pythonIn(main));
const sameDependencies = canShare && readDependencies(main) === readDependencies(REPO_ROOT);

export const PYTHON = sameDependencies ? pythonIn(main) : ownPython;

export function requirePython() {
  if (sameDependencies) {
    // The shared environment has the main checkout's API installed, so put this worktree's code ahead of it.
    process.env.PYTHONPATH = [path.join(REPO_ROOT, "apps", "api"), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter);
  } else if (canShare) {
    console.error(
      `This worktree's Python dependencies differ from ${main}, so it cannot share that environment. ` +
        'Follow "Local development" in README.md to create one here.',
    );
    process.exit(1);
  } else if (!existsSync(PYTHON)) {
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
