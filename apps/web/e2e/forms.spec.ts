import { API_URL, createEmptyCase, expect, savePage, test } from "./fixtures";

test("switching form tabs shows and saves the form that was picked", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Form Tabs Example");
  await page.goto(`/form-ingestion?form=i130&caseId=${caseId}`);
  await expect(page.getByRole("heading", { level: 1, name: "Petition for Alien Relative" })).toBeVisible();

  await page.getByRole("navigation", { name: "Packet forms" }).getByRole("link", { name: /^I-130A/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Supplemental Information for Spouse Beneficiary" })).toBeVisible();
  await page.getByRole("textbox", { name: "Beneficiary given name" }).fill("Robin");
  await savePage(page);

  const savedName = async (form: string) =>
    (await (await request.get(`${API_URL}/cases/${caseId}/forms/${form}/ingestion`)).json()).answers.beneficiary_first_name;
  expect(await savedName("i130a")).toBe("Robin");
  expect(await savedName("i130")).toBeUndefined();
});

test("refilling a form keeps what was typed but not saved", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Refill Example");
  await page.goto(`/form-ingestion?form=i130a&caseId=${caseId}`);
  const middleName = page.getByRole("textbox", { name: "Beneficiary middle name" });
  await middleName.fill("Quinn");
  await page.getByText("Import answers").click();
  await page.getByRole("button", { name: /^Refill from other forms/ }).click();
  await expect(page.getByRole("status").filter({ hasText: /^Pulled \d+ answers/ })).toBeVisible();
  await expect(middleName).toHaveValue("Quinn");
});

test("answers stay locked while a page is saving, and the remaining count follows the save", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Saving Example");
  await page.goto(`/form-ingestion?form=i130a&caseId=${caseId}`);
  const tab = page.getByRole("navigation", { name: "Packet forms" }).getByRole("link", { name: /^I-130A/ });
  const count = async () => Number((await tab.innerText()).match(/(\d+) left/)?.[1]);
  await expect(tab).toContainText(/\d+ left/);
  const before = await count();

  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/forms/i130a/ingestion/page", async (route) => {
    await held;
    await route.continue();
  });
  const givenName = page.getByRole("textbox", { name: "Beneficiary given name" });
  await givenName.fill("Robin");
  const save = page.getByRole("button", { name: "Save page" });
  await save.click();
  await expect(givenName).toBeDisabled();
  await expect(save).toBeDisabled();
  release();
  await expect(save).toBeHidden();
  await expect(givenName).toHaveValue("Robin");
  await expect.poll(count).toBe(before - 1);
});

test("an old plain-text address history on the I-130A is shown and kept", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Address History Example");
  const oldText = "12 Old Road, Austin TX 78701, 2022-2024";
  const oldPage = { page_id: "i130a_address_history", answers: { beneficiary_prior_address_history: oldText } };
  expect((await request.post(`${API_URL}/cases/${caseId}/forms/i130a/ingestion/page`, { data: oldPage })).ok()).toBe(true);
  await page.goto(`/form-ingestion?form=i130a&caseId=${caseId}`);
  await page.getByRole("navigation", { name: "Form pages" }).getByRole("button", { name: "Address History" }).click();
  await expect(page.getByText(oldText)).toBeVisible();
  await page.getByRole("button", { name: "+ Add another entry" }).click();
  await expect(page.getByText("Entry 2")).toBeVisible();
  await expect(page.getByText(oldText)).toBeVisible();
});
