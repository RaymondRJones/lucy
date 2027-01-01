#!/usr/bin/env node

// Runs the browser tests against their own API and web servers, with a temporary database and temporary folders,
// so they never touch storage/ or a server that is already running. Extra arguments go to Playwright.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { requirePython } from "./python.mjs";

const WEB_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "apps", "web");

function listen() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve(server));
  });
}

// Holds both ports open until each is known, so they cannot be the same one.
async function freePorts() {
  const servers = [await listen(), await listen()];
  const ports = servers.map((server) => server.address().port);
  await Promise.all(servers.map((server) => new Promise((resolve) => server.close(resolve))));
  return ports;
}

requirePython();

const [apiPort, webPort] = await freePorts();
const apiUrl = `http://localhost:${apiPort}`;
const webUrl = `http://localhost:${webPort}`;
const dataDir = mkdtempSync(path.join(os.tmpdir(), "lucy-web-tests-"));
for (const folder of ["uploads", "generated"]) {
  mkdirSync(path.join(dataDir, folder));
}

// Next.js points these at whichever folder it last built into, so put them back afterward.
const nextFiles = ["next-env.d.ts", "tsconfig.json"].map((name) => path.join(WEB_DIR, name));
const nextFileContents = nextFiles.map((file) => readFileSync(file));

const playwright = createRequire(path.join(WEB_DIR, "package.json")).resolve("@playwright/test/cli");
const child = spawn(process.execPath, [playwright, "test", ...process.argv.slice(2)], {
  cwd: WEB_DIR,
  stdio: "inherit",
  env: {
    ...process.env,
    GREEN_CARD_PACKET_DATABASE_URL: `sqlite:///${path.join(dataDir, "app.db").replaceAll("\\", "/")}`,
    GREEN_CARD_PACKET_UPLOAD_DIR: path.join(dataDir, "uploads"),
    GREEN_CARD_PACKET_GENERATED_DIR: path.join(dataDir, "generated"),
    GREEN_CARD_PACKET_CORS_ORIGINS: JSON.stringify([webUrl]),
    NEXT_PUBLIC_API_BASE_URL: apiUrl,
    NEXT_TELEMETRY_DISABLED: "1",
    LUCY_TEST_WEB_URL: webUrl,
  },
});

// Ctrl+C reaches Playwright too, so wait for it to stop its servers before removing their files.
process.on("SIGINT", () => {});
process.on("SIGTERM", () => child.kill("SIGTERM"));
child.on("exit", (code) => {
  nextFiles.forEach((file, index) => writeFileSync(file, nextFileContents[index]));
  try {
    rmSync(dataDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch (error) {
    console.warn(`Could not remove ${dataDir}: ${error.message}`);
  }
  process.exit(code ?? 1);
});
