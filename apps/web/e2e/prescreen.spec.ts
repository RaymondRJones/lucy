import type { Page } from "@playwright/test";

import { API_URL, createEmptyCase, expect, savePage, test } from "./fixtures";

async function choose(page: Page, question: string, answer: string) {
  await page.getByRole("radiogroup", { name: question }).getByRole("radio", { name: answer, exact: true }).click();
}

async function select(page: Page, question: string, answer: string) {
  await page.getByRole("combobox", { name: question }).selectOption({ label: answer });
}

async function fill(page: Page, answers: Record<string, string>) {
  for (const [field, value] of Object.entries(answers)) {
    await page.getByLabel(field, { exact: true }).fill(value);
  }
}

test("a cleared prescreen answer stays cleared", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Cleared Answer Example");
  const answers = {
    beneficiary_location: "usa",
    i130_filing_status: "pending",
    i130_receipt_number: "MSC0000000000",
    bona_fide_evidence_categories: ["joint_lease_mortgage"],
  };
  expect((await request.post(`${API_URL}/cases/${caseId}/prescreen`, { data: { answers } })).ok()).toBe(true);
  const formPages = page.getByRole("navigation", { name: "Form pages" });
  const receipt = page.getByRole("textbox", { name: "What is the I-130 receipt number?" });
  const lease = page.getByRole("button", { name: "Joint lease or mortgage" });

  await page.goto(`/prescreen?caseId=${caseId}`);
  await formPages.getByRole("button", { name: "Required forms" }).click();
  await expect(receipt).toHaveValue("MSC0000000000");
  await receipt.fill("");
  await savePage(page);
  await expect(receipt).toHaveValue("");
  await formPages.getByRole("button", { name: "Evidence builder" }).click();
  await expect(lease).toHaveAttribute("aria-pressed", "true");
  await lease.click();
  await savePage(page);

  await page.reload();
  await formPages.getByRole("button", { name: "Required forms" }).click();
  await expect(receipt).toHaveValue("");
  await formPages.getByRole("button", { name: "Evidence builder" }).click();
  await expect(lease).toHaveAttribute("aria-pressed", "false");
});

test("a case with a denied I-130 is shown as paused, not as needing every form", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Paused Example");
  const answers = { i130_filing_status: "denied_revoked_withdrawn" };
  expect((await request.post(`${API_URL}/cases/${caseId}/prescreen`, { data: { answers } })).ok()).toBe(true);
  await page.route("**/cases/*/prescreen", async (route) => {
    const response = await route.fetch();
    const state = await response.json();
    // Only the finished state matters here, so skip answering every question.
    state.evaluation = { ...state.evaluation, completion_pct: 100 };
    await route.fulfill({ response, json: state });
  });
  await page.goto(`/prescreen?caseId=${caseId}`);
  await expect(page.getByRole("heading", { name: "Your packet is paused" })).toBeVisible();
  await expect(page.getByText(/Your packet needs/)).toHaveCount(0);
});

test("starting a new packet does not reopen the last case", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Earlier Example");
  await page.goto(`/prescreen?caseId=${caseId}`);
  await expect(page.getByLabel(/^Case: Earlier Example/)).toBeVisible();
  await page.goto("/how-it-works");
  await page.getByRole("link", { name: "Start a new packet" }).click();
  await expect(page.getByRole("heading", { name: "Start a new case" })).toBeVisible();
});

test("a new case goes from the prescreen to a checklist built from its answers", async ({ page }) => {
  await page.goto("/prescreen");
  await page.getByLabel("Case name").fill("Robin and Sam Example");
  await page.getByLabel("Beneficiary's country").fill("Colombia");
  await page.getByRole("button", { name: "Create case and start" }).click();

  const pages: Array<[string, () => Promise<void>]> = [
    [
      "Case type",
      async () => {
        await select(page, "What kind of green card packet are you building?", "U.S. citizen filing for spouse");
        await select(page, "Is the petitioning spouse a U.S. citizen?", "Yes, U.S. citizen");
        await choose(page, "Are the petitioner and beneficiary legally married to each other?", "Yes");
      },
    ],
    [
      "Identity",
      () =>
        fill(page, {
          "Legal first name": "Robin",
          "Legal last name": "Example",
          "Date of birth": "1994-05-06",
          "Country of birth": "Colombia",
          "Country of citizenship": "Colombia",
        }),
    ],
    [
      "Eligibility gate",
      async () => {
        // Later questions on this page appear once the earlier answers are saved.
        await select(page, "Where is the foreign spouse living now?", "Inside the United States");
        await select(page, "What is the foreign spouse's current immigration status or situation?", "F-1 student");
        await savePage(page);
        await select(page, "How did the foreign spouse last enter the United States?", "Entered with a visa and was inspected/admitted");
        await savePage(page);
        await fill(page, { "Class of admission": "F-1", "Most recent arrival date": "2022-08-15" });
      },
    ],
    [
      "Required forms",
      async () => {
        await select(page, "Has Form I-130 already been filed for this spouse?", "No, prepare it with this packet");
        await choose(page, "Should the spouse request work authorization", "Yes");
        await choose(page, "Should the spouse request advance parole", "No");
      },
    ],
    [
      "Address history",
      async () => {
        await fill(page, {
          "Street address": "100 Sample Street",
          City: "Austin",
          State: "TX",
          "ZIP code": "78701",
          "Date they started living there": "2020-01-15",
        });
        await choose(page, "Is this also the mailing address?", "Yes");
        await choose(page, "Has the applicant lived here for at least 5 years?", "Yes");
      },
    ],
    [
      "Marriage",
      async () => {
        await fill(page, { "Marriage date": "2024-06-01" });
        await choose(page, "Is this the first marriage for both spouses?", "Yes");
        await choose(page, "Are any children being included in this same packet?", "No");
      },
    ],
    [
      "Evidence builder",
      async () => {
        await page.getByRole("button", { name: "Joint lease or mortgage" }).click();
        await choose(page, "Does the foreign spouse have a birth certificate", "Yes");
        await choose(page, "Any maiden names, aliases", "No");
        await choose(page, "Will the U.S. citizen spouse be the sponsor?", "Yes");
        await select(page, "Sponsor employment status", "Employed");
        await fill(page, { "Household size": "2" });
        await choose(page, "Do you already have a sealed Form I-693", "Yes");
        await choose(page, "Will any supporting civil document need an English translation?", "No");
      },
    ],
    [
      "Financial support",
      () => select(page, "Is the applicant selecting a public charge exempt category?", "No exempt category; complete the questions"),
    ],
    [
      "Risk screening",
      async () => {
        for (const none of await page.getByRole("button", { name: "None of these" }).all()) {
          await none.click();
        }
        await choose(page, "Has the foreign spouse had a prior immigration denial?", "No");
        await choose(page, "Has the foreign spouse ever been arrested", "No");
        await choose(page, "Has the foreign spouse ever been in removal", "No");
        await choose(page, "Any military, weapons, security", "No");
      },
    ],
  ];
  for (const [title, answerPage] of pages) {
    await page.getByRole("navigation", { name: "Form pages" }).getByRole("button", { name: title }).click();
    await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
    await answerPage();
    await savePage(page);
  }

  await expect(page.getByText("Prescreen complete")).toBeVisible();
  await page.getByRole("button", { name: "Build checklist" }).click();
  await expect(page.getByRole("status").filter({ hasText: /checklist generated/i })).toBeVisible();

  // The checklist follows the answers: a work permit was requested, travel was not.
  const steps = page.getByRole("navigation", { name: "Packet steps" });
  await steps.getByRole("link", { name: "Checklist" }).click();
  await expect(page.getByRole("heading", { name: "Checklist", level: 1 })).toBeVisible();
  await page.getByRole("tab", { name: /^I-130(?!A)/ }).click();
  await expect(page.getByRole("checkbox", { name: /marriage certificate/i })).toBeEnabled();
  await expect(page.getByRole("tab", { name: /^I-765/ })).toBeVisible();
  await expect(page.getByRole("tab", { name: /^I-131/ })).toHaveCount(0);

  // The answers were saved, not just shown.
  await steps.getByRole("link", { name: "Prescreen" }).click();
  await page.getByText("Edit your prescreen answers").click();
  await page.getByRole("navigation", { name: "Form pages" }).getByRole("button", { name: "Identity" }).click();
  await expect(page.getByLabel("Legal first name", { exact: true })).toHaveValue("Robin");
});
