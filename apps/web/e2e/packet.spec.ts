import { API_URL, SAMPLE_PDF, answerConfirm, createEmptyCase, expect, test } from "./fixtures";

test("evidence can be uploaded, replaced, added to, and cancelled", async ({ page, request }) => {
  const caseId = await createEmptyCase(request, "Upload Example");
  await page.goto(`/packet-assembly?caseId=${caseId}`);

  const row = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Petitioner proof of U.S. citizenship" }) });
  const attachedFiles = row.getByRole("button", { name: /^Remove / });
  const sampleFile = row.getByRole("button", { name: "Remove sample-upload.pdf" });
  const photoFile = row.getByRole("button", { name: "Remove passport-photo.jpg" });
  const fileInput = row.getByLabel(/for Petitioner proof of U\.S\. citizenship$/);
  const upload = row.getByRole("button", { name: "Upload", exact: true });
  await expect(row).toBeVisible();
  const photo = { name: "passport-photo.jpg", mimeType: "image/jpeg", buffer: await page.screenshot({ type: "jpeg" }) };

  await fileInput.setInputFiles(SAMPLE_PDF);
  await upload.click();
  await expect(sampleFile).toBeVisible();
  await expect(attachedFiles).toHaveCount(1);

  // Cancel keeps the attached file and forgets the one that was chosen.
  await row.getByRole("button", { name: "Replace file" }).click();
  await fileInput.setInputFiles(photo);
  await expect(upload).toBeEnabled();
  await row.getByRole("button", { name: "Cancel" }).click();
  await expect(upload).toBeHidden();
  await expect(sampleFile).toBeVisible();

  await row.getByRole("button", { name: "Replace file" }).click();
  await expect(upload).toBeDisabled();
  await fileInput.setInputFiles(photo);
  await upload.click();
  await expect(photoFile).toBeVisible();
  await expect(attachedFiles).toHaveCount(1);

  await row.getByRole("button", { name: "Add another" }).click();
  await fileInput.setInputFiles(SAMPLE_PDF);
  await upload.click();
  await expect(sampleFile).toBeVisible();
  await expect(attachedFiles).toHaveCount(2);

  // A file Lucy cannot read is refused, and does not count as attached after a reload.
  await row.getByRole("button", { name: "Add another" }).click();
  await fileInput.setInputFiles({ name: "damaged.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a PDF") });
  await upload.click();
  await expect(page.getByRole("alert").filter({ hasText: "not a readable PDF, JPG, or PNG" })).toBeVisible();
  await page.reload();
  await expect(photoFile).toBeVisible();
  await expect(attachedFiles).toHaveCount(2);
});

test("a packet with card details can be assembled and its payment files deleted", async ({ page, request, completeCaseId }) => {
  await page.goto(`/packet-assembly?caseId=${completeCaseId}`);
  await expect(page.getByRole("group", { name: "Fees to pay" }).getByRole("checkbox").first()).toBeChecked();

  // PR #6 folds the card fields away until they are asked for.
  const addCard = page.getByRole("button", { name: "Add card details" });
  if (await addCard.isVisible()) {
    await addCard.click();
  }
  await page.getByLabel("Cardholder name").fill("Mia Example");
  await page.getByLabel("Card type").selectOption("Visa");
  // Stripe's published test number. It belongs to no real account.
  await page.getByLabel("Card number").fill("4242424242424242");
  await page.getByLabel("Month", { exact: true }).fill("12");
  await page.getByLabel("Year", { exact: true }).fill("2034");
  await page.getByLabel("CVV").fill("123");
  await page.getByLabel("Street address").fill("100 Sample Street");
  await page.getByLabel("City", { exact: true }).fill("Austin");
  await page.getByLabel("State", { exact: true }).fill("TX");
  await page.getByLabel("ZIP code").fill("78701");
  await page.getByRole("button", { name: "Assemble full packet" }).click();

  const packetLink = page.getByRole("link", { name: "Open packet PDF" });
  await expect(packetLink).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("Packet ready")).toBeVisible();
  const packetUrl = (await packetLink.getAttribute("href")) ?? "";
  const packet = await request.get(packetUrl);
  expect(packet.status()).toBe(200);
  expect((await packet.body()).subarray(0, 5).toString()).toBe("%PDF-");

  const deletePayment = page.getByRole("button", { name: "Delete payment files" });
  await answerConfirm(page, "dismiss", () => deletePayment.click());
  await expect(packetLink).toBeVisible();
  expect((await request.get(packetUrl)).status()).toBe(200);

  expect(await answerConfirm(page, "accept", () => deletePayment.click())).toContain("Delete the payment forms");
  await expect(packetLink).toBeHidden();
  await expect(page.getByRole("status").filter({ hasText: /^Deleted the packet/ })).toBeVisible();
  expect((await request.get(packetUrl)).status()).toBe(404);
  expect((await request.get(`${API_URL}/cases/${completeCaseId}`)).status()).toBe(200);
});
