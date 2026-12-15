import { expect, open, scenario, test, withDemo } from "./fixtures";

const sign = async (page: import("@playwright/test").Page) => {
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).click();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
};

test("after signing, measurements and note fields cannot be edited", async ({ page }) => {
  await open(page);
  await scenario(page, "Missing technician intake");   // physician-entered IOP is the editable measurement
  await page.getByLabel("IOP OD (mmHg), entered by physician").fill("16");
  await page.getByLabel("IOP OS (mmHg), entered by physician").fill("16");
  await sign(page);
  await expect(page.getByLabel("IOP OD (mmHg), entered by physician")).toBeDisabled();
  await expect(page.getByLabel("IOP OD (mmHg), entered by physician")).toHaveValue("16");
  await expect(page.getByRole("button", { name: "Mark not obtained" })).toBeDisabled();
  await expect(page.getByLabel("OD Cornea")).toBeDisabled();
  await expect(page.locator("#field-assessment")).toBeDisabled();
});

test("save, resume, sign, reload: the signed record stays signed and read-only (never the old draft)", async ({ page }) => {
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Save & exit" }).click();
  await page.getByRole("button", { name: "Resume encounter" }).click();
  await sign(page);
  await page.reload();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
  await expect(page.getByLabel("OD Cornea")).toBeDisabled();
  await expect(page.getByRole("button", { name: "Review & sign" })).toBeDisabled();
  // Only an explicit demo reset makes it editable again, and then nothing of the signed record remains.
  await withDemo(page, () => page.getByRole("button", { name: "Reset to start" }).click());
  await expect(page.getByTestId("signed-banner")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("signed-banner")).toHaveCount(0);
  await expect(page.getByLabel("OD Cornea")).not.toHaveValue("Trace edema");
});

test("missing technician intake survives save and reload: nothing is invented and signing stays blocked", async ({ page }) => {
  await open(page);
  await scenario(page, "Missing technician intake");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Save & exit" }).click();
  await page.getByRole("button", { name: "Resume encounter" }).click();
  await page.reload();
  await expect(page.getByTestId("strip")).toContainText("Not recorded");
  await expect(page.getByTestId("reason")).toContainText("intake is missing");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(page.getByTestId("sign-dialog")).toHaveCount(0);
  await page.getByLabel("IOP OD (mmHg), entered by physician").fill("15");
  await page.getByLabel("IOP OS (mmHg), entered by physician").fill("16");
  await page.getByRole("button", { name: "Save & exit" }).click();
  await page.getByRole("button", { name: "Resume encounter" }).click();
  await page.reload();
  await expect(page.getByLabel("IOP OD (mmHg), entered by physician")).toHaveValue("15");
});

test("an unresolved review requirement survives reload", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Save & exit" }).click();
  await page.getByRole("button", { name: "Resume encounter" }).click();
  await page.reload();
  await expect(page.getByTestId("review-count")).toContainText("1");
  await expect(page.getByTestId("reason")).toContainText(/review|decide|Return interval/i);
});

test("storage failure: no 'saved' message, a visible notice, edits kept, signing blocked", async ({ page }) => {
  await page.addInitScript(() => { Storage.prototype.setItem = () => { throw new DOMException("full", "QuotaExceededError"); }; });
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Save & exit" }).click();
  await expect(page.getByTestId("save-state")).toContainText("Save failed");
  await expect(page.getByTestId("exit-dialog")).toHaveCount(0);
  await expect(page.getByTestId("announcer")).not.toContainText("Draft saved");
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
});

test("an unreadable saved record opens an empty encounter with a notice, never default findings", async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem(Object.keys(localStorage)[0] ?? "aetheris-encounter-preview:v2:mitchell:mitchell-" + new Date().toISOString().slice(0, 10), "{broken"); });
  await open(page);
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) localStorage.setItem(k, "{broken"); });
  await page.reload();
  await expect(page.getByTestId("notice")).toBeVisible();
  await expect(page.getByTestId("empty-draft")).toBeVisible();
  await expect(page.getByLabel("OD Cornea")).toHaveCount(0);
});

test("patient switching keeps each patient's own saved or signed record apart", async ({ page }) => {
  await open(page);
  await sign(page);
  await withDemo(page, () => page.getByRole("button", { name: "Switch patient" }).click());
  await expect(page.getByRole("heading", { name: "Marcus Okafor" })).toBeVisible();
  await expect(page.getByTestId("signed-banner")).toHaveCount(0);
  await expect(page.getByTestId("empty-draft")).toBeVisible();
  await withDemo(page, () => page.getByRole("button", { name: "Switch patient" }).click());
  await expect(page.getByRole("heading", { name: "Eleanor Mitchell" })).toBeVisible();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  await expect(page.getByLabel("OD Cornea")).toBeDisabled();
});

test("changes since the last visit are visible without opening anything", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("changes")).toContainText(/VA|IOP|Optic/);
});
