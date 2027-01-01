import { execFileSync } from "node:child_process";
import path from "node:path";
import { test as base, expect, type APIRequestContext, type Page } from "@playwright/test";

const REPO_ROOT = path.resolve(__dirname, "../../..");
export const API_URL = `${process.env.NEXT_PUBLIC_API_BASE_URL}/api/v1`;
export const SAMPLE_PDF = path.join(REPO_ROOT, "docs/postman/fixtures/sample-upload.pdf");

// A made-up couple with every form answered and every file attached.
function seedCompleteCase(): string {
  const output = execFileSync(
    process.execPath,
    ["scripts/python.mjs", "-m", "app.cli.seed_packet_scenarios", "--only", "tx-work-only", "--no-generate-packets"],
    { cwd: REPO_ROOT, encoding: "utf8", env: { ...process.env, PYTHONPATH: path.join(REPO_ROOT, "apps/api") } },
  );
  return JSON.parse(output).scenarios[0].case_id;
}

export const test = base.extend<object, { completeCaseId: string }>({
  completeCaseId: [
    async ({}, provide) => {
      await provide(seedCompleteCase());
    },
    { scope: "worker" },
  ],
});

// A case with a checklist but no answers and no files.
export async function createEmptyCase(request: APIRequestContext, caseName: string): Promise<string> {
  const created = await request.post(`${API_URL}/cases`, { data: { case_name: caseName } });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  expect((await request.post(`${API_URL}/cases/${id}/checklist/generate`)).ok()).toBe(true);
  return id;
}

export async function savePage(page: Page) {
  const save = page.getByRole("button", { name: /^Save( page)?$/ });
  await save.click();
  // The button goes away once there is nothing left to save.
  await expect(save).toBeHidden();
}

// Answers the browser confirmation that an action opens, and returns what it asked.
export async function answerConfirm(page: Page, answer: "accept" | "dismiss", action: () => Promise<void>): Promise<string> {
  const question = page.waitForEvent("dialog").then(async (dialog) => {
    await dialog[answer]();
    return dialog.message();
  });
  await action();
  return question;
}

export { expect };
