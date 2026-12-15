import { draftReady, expect, open, resetToStart, tabTo, test } from "./fixtures";

const primaryFooter = "footer.footer .btn.primary";

test("keyboard only: review decision, sign dialog (trap, Escape, restore) and simulated signature", async ({ page }) => {
  await open(page);
  await tabTo(page, "#review-follow_up_unclear");
  await expect(page.getByRole("button", { name: "Keep 6 months" })).toBeFocused();
  // Visible focus ring.
  const ring = await page.evaluate(() => { const c = getComputedStyle(document.activeElement!); return { style: c.outlineStyle, w: parseFloat(c.outlineWidth) }; });
  expect(ring.style).not.toBe("none"); expect(ring.w).toBeGreaterThanOrEqual(2);
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("reason")).toContainText("Ready to review and sign");
  await tabTo(page, primaryFooter);
  await page.keyboard.press("Enter");
  const dlg = page.getByRole("dialog", { name: "Review & sign" });
  await expect(dlg).toBeVisible();
  await expect(page.getByRole("button", { name: "Simulate signature" })).toBeFocused();
  for (let i = 0; i < 8; i++) { await page.keyboard.press("Tab"); expect(await page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'))).toBe(true); }
  for (let i = 0; i < 8; i++) { await page.keyboard.press("Shift+Tab"); expect(await page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'))).toBe(true); }
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Review & sign" })).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Simulate signature" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  await expect(page.getByTestId("announcer")).toContainText("Signature simulated");
});

test("keyboard only: dictate, finish, review and sign from an empty encounter", async ({ page }) => {
  await open(page);
  await resetToStart(page);
  await tabTo(page, "#dictation");
  await page.keyboard.press("Enter");                       // Start dictation
  await expect(page.getByTestId("dictation").getByText("Repeat the visual field")).toBeVisible({ timeout: 15_000 });
  await page.keyboard.press("Tab");                         // next control is Finish
  await expect(page.getByRole("button", { name: "Finish" })).toBeFocused();
  await page.keyboard.press("Enter");
  await draftReady(page);
  await tabTo(page, "#review-follow_up_unclear"); await page.keyboard.press("Enter");
  await tabTo(page, primaryFooter); await page.keyboard.press("Enter");
  await page.keyboard.press("Enter");                       // autofocused "Simulate signature"
  await expect(page.getByTestId("signed-banner")).toBeVisible();
});

test("tabs support arrow keys and every control has an accessible name", async ({ page }) => {
  await open(page);
  await page.getByRole("tab", { name: "Draft" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const unnamed = await page.evaluate(() => {
    const bad: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>("button, input, select, textarea, [role=tab], a[href]")) {
      const lab = el.getAttribute("aria-label") || (el.getAttribute("aria-labelledby") && document.getElementById(el.getAttribute("aria-labelledby")!)?.textContent) ||
        (el as HTMLInputElement).labels?.[0]?.textContent || el.textContent?.trim() || el.getAttribute("title");
      if (!lab?.trim()) bad.push(el.outerHTML.slice(0, 90));
    }
    return bad;
  });
  expect(unnamed).toEqual([]);
});

test("text contrast meets WCAG AA on the main screen, review state and signed state", async ({ page }) => {
  await open(page, { width: 1568, height: 1003 });
  const measure = () => page.evaluate(() => {
    const parse = (c: string) => (c.match(/[\d.]+/g) ?? []).map(Number);
    const lum = ([r, g, b]: number[]) => { const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
    const bgOf = (el: Element): number[] => {
      for (let e: Element | null = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c.length >= 3 && (c[3] ?? 1) > 0.5) return c; }
      return [255, 255, 255];
    };
    const fails: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const t = n.textContent?.trim(); const el = n.parentElement;
      if (!t || !el || el.closest(".sr-only,[disabled],[aria-disabled=true],svg,textarea,input")) continue;
      const st = getComputedStyle(el); if (st.visibility === "hidden" || st.display === "none" || el.offsetParent === null && st.position !== "fixed") continue;
      const fg = parse(st.color); const bg = bgOf(el);
      const l1 = lum(fg), l2 = lum(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      const large = parseFloat(st.fontSize) >= 24 || (parseFloat(st.fontSize) >= 18.66 && Number(st.fontWeight) >= 700);
      if (ratio < (large ? 3 : 4.5)) fails.push(`${ratio.toFixed(2)} ${st.color} on rgb(${bg.slice(0, 3)}) "${t.slice(0, 30)}"`);
    }
    return [...new Set(fails)];
  });
  expect(await measure(), "main/review state").toEqual([]);
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click();
  await page.getByRole("button", { name: "Simulate signature" }).click();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  expect(await measure(), "signed state").toEqual([]);
});

test("primary controls are at least 44 px tall; reduced motion leaves no running animation", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page, { width: 1568, height: 1003 });
  for (const sel of [primaryFooter, "#dictation", "footer.footer .btn:not(.primary)", "[role=tab]"]) {
    for (const el of await page.locator(sel).all()) { const b = (await el.boundingBox())!; expect(b.height, sel).toBeGreaterThanOrEqual(43.5); }
  }
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
  expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
});
