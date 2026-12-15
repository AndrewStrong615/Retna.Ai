import { counts, dictateAll, draftReady, expect, open, resetToStart, scenario, test, withDemo } from "./fixtures";

test("reference screen: after dictation, one outstanding review item, signing blocked with a visible reason", async ({ page }) => {
  await open(page, { width: 1568, height: 1003 });
  await expect(page.getByRole("heading", { name: "Eleanor Mitchell" })).toBeVisible();
  await expect(page.getByText("Demo patient").first()).toBeVisible();
  const strip = page.getByTestId("strip");
  await expect(strip).toContainText("20/25"); await expect(strip).toContainText("20/20");
  await expect(strip).toContainText("16"); await expect(strip).toContainText("17");
  await expect(page.getByTestId("review-count")).toHaveText("1 to review");
  await expect(page.getByTestId("reason")).toContainText("Return interval unclear");
  await expect(page.getByRole("button", { name: "Review & sign" })).toHaveAttribute("aria-disabled", "true");
  // Undocumented findings are shown as not documented, never as a normal value.
  await expect(page.getByLabel("OD Lens")).toHaveValue("");
  await expect(page.getByLabel("OD Lens")).toHaveAttribute("placeholder", "Not documented");
});

test("routine visit from start to simulated signature, with measured interaction counts", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await expect(page.getByTestId("empty-draft")).toContainText("No draft yet");
  await dictateAll(page);                                  // click 1 (start), click 2 (finish)
  await draftReady(page);
  await page.getByRole("button", { name: "Keep 6 months" }).click();            // click 3: the one real decision
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });            // click 4
  await page.getByRole("button", { name: "Simulate signature" }).click();       // click 5
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  const c = await counts(page);
  // Physician interactions only. Simulated dictation time and waiting are not counted or timed here.
  console.log(`ROUTINE FLOW interactions: ${JSON.stringify(c)}`);
  expect(c).toEqual({ clicks: 5, keys: 0, nav: 0, decisions: 1 });
  // Read-only record.
  await expect(page.getByLabel("OD Cornea")).toBeDisabled();
});

test("delayed last sentence appears exactly once; provisional text is visibly distinct and then final", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await page.getByRole("button", { name: "Start dictation" }).click();
  await page.getByRole("tab", { name: "Transcript" }).click();
  await expect(page.locator(".seg.prov").first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Provisional").first()).toBeVisible();
  await expect(page.getByTestId("note").getByText("Repeat the visual field")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Finish" }).click();
  await page.getByRole("button", { name: "Finish" }).click({ force: true, trial: true }).catch(() => {});
  await draftReady(page);
  await expect(page.getByTestId("note").locator(".seg", { hasText: "Repeat the visual field before the next visit." })).toHaveCount(1);
  await expect(page.locator(".seg.prov")).toHaveCount(0);
});

test("pause and resume keep the transcript and do not duplicate segments", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await page.getByRole("button", { name: "Start dictation" }).click();
  await page.getByRole("tab", { name: "Transcript" }).click();
  await expect(page.getByTestId("note").locator(".seg", { hasText: "Eleanor Mitchell, sixty-eight" })).toBeVisible({ timeout: 8000 });
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByTestId("dict-status")).toHaveText("Paused");
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(page.getByTestId("dict-status")).toContainText("Recording");
  await expect(page.getByTestId("note").locator(".seg", { hasText: "Right eye: cornea clear" })).toHaveCount(1, { timeout: 8000 });
});

test("signing is blocked by an unresolved item, then by dictation; the reason is visible and focus moves to it", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(page.getByTestId("sign-dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Keep 6 months" })).toBeFocused();
  await resetToStart(page);
  await expect(page.getByTestId("reason")).toContainText("No draft yet");
  await page.getByRole("button", { name: "Start dictation" }).click();
  await expect(page.getByTestId("reason")).toContainText("Dictation is running");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(page.getByTestId("sign-dialog")).toHaveCount(0);
});

test("mock server rejection keeps the draft; double click signs once; edits survive", async ({ page }) => {
  await open(page);
  await scenario(page, "Next signature rejected");
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).dblclick();
  await expect(page.getByRole("alert").filter({ hasText: "rejected the signature" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).dblclick();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
});

test("save failure blocks signing, keeps edits, and Retry recovers", async ({ page }) => {
  await open(page);
  await scenario(page, "Next save fails");
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Save & exit" }).click();
  await expect(page.getByTestId("save-state")).toContainText("Save failed");
  await expect(page.getByTestId("reason")).toContainText("last save failed");
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(page.getByTestId("sign-dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByTestId("save-state")).toContainText("Saved");
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
});

test("correcting one OD field leaves OS and the other review issue alone; source and history show it", async ({ page }) => {
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await expect(page.getByLabel("OS Cornea")).toHaveValue("Clear");
  await expect(page.getByTestId("review-follow_up_unclear")).toContainText("Needs your decision");
  await page.getByRole("button", { name: "Show source for cornea od" }).click();
  await expect(page.getByTestId("evidence")).toContainText("You edited this");
  await expect(page.getByTestId("evidence")).toContainText("Originally: “Clear”");
  await page.getByRole("button", { name: /Edit history/ }).click();
  await expect(page.getByRole("dialog", { name: "Edit history" })).toContainText("Trace edema");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("review-count")).toHaveText("1 to review");
});

test("selected finding shows the dictated source words", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Show source for optic nerve od" }).click();
  await expect(page.getByTestId("evidence")).toContainText("cup to disc point six five");
});

test("a missing required assessment cannot be dismissed; writing one clears it", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.locator("#field-assessment").fill("");
  await expect(page.getByTestId("reason")).toContainText("assessment is required");
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(page.getByTestId("sign-dialog")).toHaveCount(0);
  await expect(page.locator("#field-assessment")).toBeFocused();
  await page.locator("#field-assessment").fill("Primary open-angle glaucoma, both eyes.");
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
});

test("editing the transcript invalidates the draft until the physician reconciles", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("tab", { name: "Transcript" }).click();
  await page.getByLabel("Edit transcript text").fill("Edited text that the demo cannot understand");
  await expect(page.getByTestId("stale-banner")).toBeVisible();
  await expect(page.getByTestId("reason")).toContainText("transcript changed");
  await page.getByRole("button", { name: "Regenerate draft" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "complete demo script" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Keep my draft as written" }).click();
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
});

test("scenario: failed draft generation keeps dictation and Retry works", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await scenario(page, "Draft generation fails once");
  await dictateAll(page);
  await expect(page.getByRole("alert").filter({ hasText: "did not answer" }).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("tab", { name: "Transcript" }).click();
  await expect(page.getByTestId("note").locator(".seg", { hasText: "Repeat the visual field" })).toBeVisible();
  await page.getByRole("button", { name: "Retry" }).first().click();
  await draftReady(page);
});

test("scenario: stale revision blocks signing; refresh keeps edits", async ({ page }) => {
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await scenario(page, "Stale draft revision");
  await expect(page.getByTestId("stale-rev")).toBeVisible();
  await expect(page.getByTestId("reason")).toContainText("revision");
  await page.getByRole("button", { name: "Refresh revision" }).click();
  await expect(page.getByTestId("stale-rev")).toHaveCount(0);
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
});

test("scenario: missing intake shows unavailable (not normal) and requires physician entry or not obtained", async ({ page }) => {
  await open(page);
  await scenario(page, "Missing technician intake");
  await expect(page.getByTestId("strip")).toContainText("Not recorded");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await expect(page.getByTestId("reason")).toContainText("intake is missing");
  await page.getByLabel("IOP OD (mmHg), entered by physician").fill("15");
  await page.getByLabel("IOP OS (mmHg), entered by physician").fill("16");
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
});

test("save, reopen, reset: the synthetic draft resumes after reload and Reset clears it", async ({ page }) => {
  await open(page);
  await page.getByLabel("OD Cornea").fill("Trace edema");
  await page.getByRole("button", { name: "Save & exit" }).click();
  await expect(page.getByTestId("exit-dialog")).toBeVisible();
  await page.getByRole("button", { name: "Resume encounter" }).click();
  await page.reload();
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Trace edema");
  await withDemo(page, () => page.getByRole("button", { name: "Load reference screen" }).click());
  await page.reload();
  await expect(page.getByLabel("OD Cornea")).toHaveValue("Clear");
});

test("switching patients during an outstanding response never updates the next patient", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await dictateAll(page);
  await withDemo(page, () => page.getByRole("button", { name: "Switch patient" }).click());   // draft request still in flight or finalizing
  await expect(page.getByRole("heading", { name: "Marcus Okafor" })).toBeVisible();
  await page.waitForTimeout(2500); // allow any late response to land (it must be ignored)
  await expect(page.getByTestId("empty-draft")).toBeVisible();
  await expect(page.getByTestId("dict-status")).toHaveText("Ready to dictate");
});

test("after signing, the next patient has no carried-over medication, allergy, review, imaging or transcript", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Show source for optic nerve od" }).click();
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).click();
  await page.getByRole("button", { name: "Open next patient" }).click();
  await expect(page.getByRole("heading", { name: "Marcus Okafor" })).toBeVisible();
  const body = page.getByTestId("app");
  await expect(body).toContainText("Sulfonamides");
  for (const gone of ["Penicillin", "Latanoprost", "glaucoma", "Cup-to-disc", "Eleanor"]) await expect(body).not.toContainText(gone);
  await expect(page.getByTestId("empty-draft")).toBeVisible();
  await expect(page.getByTestId("evidence")).toHaveCount(0);
  // Second patient: a plain "twelve months" raises no review item at all.
  await dictateAll(page, "type two diabetes without retinopathy");
  await draftReady(page);
  await expect(page.getByTestId("review-count")).toHaveText("Nothing to review");
});

// Exception workflows. Counts are physician clicks and typed keys; dictation and waiting are simulated and not timed here.
test("exception workflow counts: one correction, and missing intake with two typed IOP values", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await dictateAll(page); await draftReady(page);                                  // 2 clicks
  await page.getByLabel("OD Cornea").fill("");
  await page.getByLabel("OD Cornea").pressSequentially("Trace edema");              // 1 field edit, typed with real key events
  await page.getByRole("button", { name: "Use 4 months" }).click();                // 1 decision
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).click();
  const a = await counts(page);
  console.log(`EXCEPTION (one correction) interactions: ${JSON.stringify(a)}`);
  expect(a.decisions).toBe(1); expect(a.clicks).toBeLessThanOrEqual(8); expect(a.keys).toBeGreaterThan(0); expect(a.keys).toBeLessThanOrEqual(16);

  await resetToStart(page);
  await scenario(page, "Missing technician intake");
  await dictateAll(page); await draftReady(page);
  await page.getByLabel("IOP OD (mmHg), entered by physician").pressSequentially("15");
  await page.getByLabel("IOP OS (mmHg), entered by physician").pressSequentially("16");
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await page.getByRole("button", { name: "Simulate signature" }).click();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  const b = await counts(page);
  console.log(`EXCEPTION (missing intake) interactions: ${JSON.stringify(b)}`);
  expect(b.keys).toBe(4);
});
