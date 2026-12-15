import { expect, open, scenario, test } from "./fixtures";

test("imaging: same eye across dates by default, labels on every panel, change eyes, close restores focus and scroll", async ({ page }) => {
  await open(page, { width: 1568, height: 1003 });
  await page.evaluate(() => window.scrollTo(0, 120));
  const opener = page.getByRole("button", { name: "Compare with prior" });
  await opener.focus();
  await opener.click();
  // The opener sits below the fold, so the click itself scrolls it into view: record the position the viewer was opened from.
  const before = await page.evaluate(() => window.scrollY);
  const dlg = page.getByTestId("imaging-viewer");
  await expect(dlg).toContainText("16 Jun 2026"); await expect(dlg).toContainText("15 Dec 2026");
  await expect(dlg.locator(".pane").nth(0)).toContainText("OD · right"); await expect(dlg.locator(".pane").nth(0)).toContainText("Prior");
  await expect(dlg.locator(".pane").nth(1)).toContainText("Current");
  await expect(dlg).toContainText("No findings are inferred");
  await expect(dlg).toContainText("1 undated OD study not used as a prior");
  await dlg.getByRole("radio", { name: /OS/ }).check();
  await expect(dlg.locator(".pane").nth(0)).toContainText("OS · left");
  await dlg.locator("label.tl", { hasText: /\d{4}/ }).first().click();
  // Blink mode shows one study at a time, announced to assistive technology, and says which one.
  await dlg.locator("label.segopt", { hasText: "Blink" }).click();
  await expect(dlg.getByRole("radio", { name: "Blink" })).toBeChecked();
  await expect(dlg.locator(".pane")).toHaveCount(1);
  await expect(dlg.locator(".pane")).toContainText("Current");
  await dlg.getByRole("button", { name: /Show prior/ }).click();
  await expect(dlg.locator(".pane")).toContainText("Prior");
  await expect(dlg.getByRole("status").filter({ hasText: "Showing prior study" })).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await expect(opener).toBeFocused();
  expect(await page.evaluate(() => window.scrollY)).toBe(before);
});

test("imaging: cross-eye comparison is explicit; no prior imaging is explained", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Compare with prior" }).click();
  const dlg = page.getByTestId("imaging-viewer");
  await dlg.getByLabel(/different eyes/).check();
  await expect(dlg).toContainText("Cross-eye comparison");
  await expect(dlg.locator(".pane").nth(1)).toContainText("OS · left");
  await page.keyboard.press("Escape");
  // Closing keeps the viewer's choices ("resume"): reopening shows the cross-eye view again until it is switched off.
  await page.getByRole("button", { name: "Compare with prior" }).click();
  await expect(dlg).toContainText("Cross-eye comparison");
  await dlg.getByLabel(/different eyes/).uncheck();
  await page.keyboard.press("Escape");
  await scenario(page, "No prior imaging");
  await page.getByRole("button", { name: "Compare with prior" }).click();
  await expect(page.getByTestId("imaging-viewer")).toContainText("No dated prior OD study is on file");
});

test("chart drawer: inspect prior findings and technician values, return to the same draft", async ({ page }) => {
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  const opener = page.getByRole("button", { name: "Open chart" });
  await opener.click();
  const dlg = page.getByTestId("chart-drawer");
  await expect(dlg).toContainText("Penicillin"); await expect(dlg).toContainText("Tech J. Alvarez");
  await expect(dlg).toContainText("Not on file (unavailable, not confirmed absent)");
  await expect(dlg).toContainText("Confirmed absent");
  await dlg.getByRole("button", { name: "Back to note" }).click();
  await expect(opener).toBeFocused();
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
});
