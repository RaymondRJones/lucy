import { API_URL, answerConfirm, createEmptyCase, expect, test } from "./fixtures";

test("a case can be deleted from the case menu after confirming", async ({ page, request }) => {
  const keptId = await createEmptyCase(request, "Kept Example");
  const deletedId = await createEmptyCase(request, "Deleted Example");
  await page.goto(`/prescreen?caseId=${deletedId}`);
  await page.getByLabel("Case: Deleted Example").click();
  const deleteCase = page.getByRole("button", { name: "Delete this case" });

  await answerConfirm(page, "dismiss", () => deleteCase.click());
  await expect(deleteCase).toBeEnabled();
  expect((await request.get(`${API_URL}/cases/${deletedId}`)).status()).toBe(200);

  expect(await answerConfirm(page, "accept", () => deleteCase.click())).toContain("Delete Deleted Example?");
  await expect(page.getByRole("heading", { name: "Start a new case" })).toBeVisible();
  const savedCases = page.getByRole("combobox", { name: "Saved cases" });
  await expect(savedCases.getByRole("option", { name: /Kept Example/ })).toHaveCount(1);
  await expect(savedCases.getByRole("option", { name: /Deleted Example/ })).toHaveCount(0);
  expect((await request.get(`${API_URL}/cases/${deletedId}`)).status()).toBe(404);
  expect((await request.get(`${API_URL}/cases/${keptId}`)).status()).toBe(200);
});

test("review says a complete case is ready and lists what an unfinished one is missing", async ({ page, request, completeCaseId }) => {
  await page.goto(`/review?caseId=${completeCaseId}`);
  await expect(page.getByRole("heading", { level: 2, name: /^(Ready|Forms and evidence are ready)/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Continue to print packet/ })).toBeVisible();

  const unfinishedId = await createEmptyCase(request, "Unfinished Example");
  await page.goto(`/review?caseId=${unfinishedId}`);
  await expect(page.getByRole("heading", { level: 2, name: /^(Not ready|Needs your attention)/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Continue to print packet/ })).toHaveCount(0);
  const openItems = page.getByRole("region", { name: "Open items" });
  await expect(openItems.getByText("The review checks have not run yet")).toBeVisible();
  await page.getByRole("button", { name: "Run checks", exact: true }).click();
  await expect(page.getByRole("button", { name: "Run checks again" })).toBeVisible();
  await expect(openItems.getByText("The review checks have not run yet")).toHaveCount(0);
  await expect(openItems.getByText(/required files are not attached/)).toBeVisible();
  await expect(openItems.getByText(/Petitioner proof of U\.S\. citizenship/).first()).toBeVisible();
});

test("the two review items can be ticked on the checklist and stay ticked", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Review Items Example");
  await page.goto(`/manage-tasks?caseId=${caseId}`);
  const confirm = page.getByRole("region", { name: "Confirm before you mail" });
  const boxes = [/current USCIS fees/, /current USCIS form editions/].map((name) => confirm.getByRole("checkbox", { name }));
  await expect(confirm.getByText(/I-130: \$[\d.]+, checked/)).toBeVisible();
  await expect(confirm.getByText(/Form I-130: edition/)).toBeVisible();
  for (const box of boxes) {
    await box.click();
    await expect(box).toBeChecked();
    await expect(box).toBeEnabled();
  }
  // Recalculating the checklist keeps both answers.
  expect((await request.post(`${API_URL}/cases/${caseId}/checklist/generate`)).ok()).toBe(true);
  await page.reload();
  for (const box of boxes) {
    await expect(box).toBeChecked();
  }
});

test("the checklist never opens another case for an unknown link", async ({ page, request }) => {
  await createEmptyCase(request, "Bystander Example");
  await page.goto("/manage-tasks?caseId=00000000-0000-4000-8000-000000000000");
  await expect(page.getByRole("alert").filter({ hasText: "Could not find that case" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Saved cases" }).first()).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the main pages do not scroll sideways", async ({ page, completeCaseId }) => {
    for (const path of ["/prescreen", "/i485-ingestion", "/form-ingestion?form=i130", "/manage-tasks", "/review", "/packet-assembly", "/"]) {
      await page.goto(`${path}${path.includes("?") ? "&" : "?"}caseId=${completeCaseId}`);
      if (path !== "/") {
        // The header names the case once its data has loaded. The open menu is the widest thing on the page.
        await page.getByLabel(/^Case: Packet scenario/).click();
        await expect(page.getByRole("button", { name: "Delete this case" })).toBeVisible();
      }
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `${path} is wider than the screen`).toBeLessThanOrEqual(0);
    }
  });
});
