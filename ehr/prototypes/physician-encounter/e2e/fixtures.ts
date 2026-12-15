import { test as base, expect, type Page } from "@playwright/test";

/** Every test: fail on unexpected page errors and on any request that leaves 127.0.0.1 (no external or API calls). */
export const test = base.extend<{ page: Page }>({
  page: async ({ page }, use) => {
    const errors: string[] = [];
    const external: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });
    page.on("request", (r) => {
      const u = r.url();
      if (!u.startsWith("http://127.0.0.1:4312/") && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u);
    });
    await use(page);
    expect(errors, "unexpected page errors").toEqual([]);
    expect(external, "requests that left the local preview").toEqual([]);
  },
});
export { expect };

export const open = async (page: Page, vp?: { width: number; height: number }) => {
  if (vp) await page.setViewportSize(vp);
  await page.goto("/");
  await expect(page.getByTestId("app")).toBeVisible();
};

const demo = (page: Page) => page.getByRole("button", { name: "Demo menu" });
/** Run something inside the demo menu, then close it again (its clicks are not counted as physician interactions). */
export async function withDemo(page: Page, fn: () => Promise<void>) {
  await demo(page).click();
  await expect(page.getByTestId("demo-menu")).toBeVisible();
  await fn();
  await demo(page).click();
  await expect(page.getByTestId("demo-menu")).toBeHidden();
}
export const resetToStart = (page: Page) => withDemo(page, () => page.getByRole("button", { name: "Reset to start" }).click());
export const scenario = (page: Page, label: string, on = true) => withDemo(page, async () => { await page.getByLabel(label).setChecked(on); });

/** Dictate the whole demo script and finish. Returns when the draft is ready. */
export async function dictateAll(page: Page, lastWords = "Repeat the visual field") {
  await page.getByRole("button", { name: "Start dictation" }).click();
  await expect(page.getByTestId("dictation").getByText(lastWords)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Finish" }).click();
}
export const draftReady = (page: Page) => expect(page.getByTestId("dict-status")).toHaveText("Draft ready", { timeout: 15_000 });

export async function counts(page: Page) {
  await demo(page).click();
  const g = async (id: string) => Number(await page.getByTestId(id).textContent());
  const out = { clicks: await g("n-clicks"), keys: await g("n-keys"), nav: await g("n-nav"), decisions: await g("n-decisions") };
  await demo(page).click();
  return out;
}

/** Press Tab until the focused element matches, so keyboard tests never click. */
export async function tabTo(page: Page, selector: string, max = 120) {
  for (let i = 0; i < max; i++) {
    const hit = await page.evaluate((sel) => !!document.activeElement?.matches(sel), selector);
    if (hit) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`Tab never reached ${selector}`);
}
