import { mkdirSync } from "node:fs";
import { draftReady, expect, open, resetToStart, scenario, test } from "./fixtures";

const OUT = process.env.SHOT_DIR ?? "/tmp/aetheris-encounter-shots";
mkdirSync(OUT, { recursive: true });
const SIZES = [
  { name: "desktop-1568x1003", width: 1568, height: 1003 },
  { name: "laptop-1366x768", width: 1366, height: 768 },
  { name: "ipad-landscape-1194x834", width: 1194, height: 834 },
  { name: "ipad-portrait-834x1194", width: 834, height: 1194 },
  { name: "zoom-200pct-784x502", width: 784, height: 502 },
];

async function layoutChecks(page: import("@playwright/test").Page, tag: string) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, `${tag}: horizontal page scroll`).toBeLessThanOrEqual(0);
  // The sticky footer must never cover the last field once scrolled to the bottom.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  const r = await page.evaluate(() => {
    const f = document.querySelector("footer.footer")!.getBoundingClientRect();
    const last = document.querySelector("#field-follow_up, [data-testid=evidence]")!;
    const cols = [...document.querySelectorAll(".grid > div")].filter((c) => (c as HTMLElement).offsetParent !== null).map((c) => c.getBoundingClientRect().bottom);
    return { footerTop: f.top, lastBottom: Math.max(...cols), field: last.getBoundingClientRect().bottom };
  });
  expect(r.lastBottom, `${tag}: content bottom vs footer`).toBeLessThanOrEqual(r.footerTop + 1);
  // Nothing wider than the viewport inside the main area, and no clipped words in the footer reason.
  const clipped = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>(".btn, .badge, .tag")].filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent?.slice(0, 30)));
  expect(clipped, `${tag}: clipped controls`).toEqual([]);
  await page.evaluate(() => window.scrollTo(0, 0));
}

for (const v of SIZES) {
  test(`layout and screenshot: ${v.name}`, async ({ page }) => {
    await open(page, v);
    await expect(page.getByRole("heading", { name: "Eleanor Mitchell" })).toBeVisible();
    await layoutChecks(page, v.name);
    await page.screenshot({ path: `${OUT}/${v.name}.png` });
    await page.screenshot({ path: `${OUT}/${v.name}-full.png`, fullPage: true });
  });
}

test("long names and a long medication list do not overflow or clip, at desktop and iPad portrait", async ({ page }) => {
  await open(page, SIZES[0]);
  await scenario(page, "Long names and medication list");
  await layoutChecks(page, "long text desktop");
  await page.screenshot({ path: `${OUT}/long-text-desktop.png` });
  await page.setViewportSize(SIZES[3]);
  await layoutChecks(page, "long text portrait");
  await page.getByRole("button", { name: "Context" }).click();
  await expect(page.getByRole("dialog", { name: "Context" })).toContainText("Synthetic medication 8");
  await page.screenshot({ path: `${OUT}/long-text-portrait-context.png` });
});

test("iPad portrait: identity stays visible while the context and dictation/imaging drawers open and restore focus", async ({ page }) => {
  await open(page, SIZES[3]);
  for (const [btn, dlg] of [["Context", "Context"], ["Dictation & imaging", "Dictation and imaging"]] as const) {
    const opener = page.getByRole("button", { name: btn });
    await opener.click();
    await expect(page.getByRole("dialog", { name: dlg })).toBeVisible();
    const box = (await page.getByRole("heading", { name: "Eleanor Mitchell" }).boundingBox())!;
    expect(box.x + box.width).toBeLessThan(834 - 100); // name is not hidden behind the drawer
    await page.screenshot({ path: `${OUT}/ipad-portrait-${btn.startsWith("Context") ? "context" : "dictation"}-drawer.png` });
    await page.keyboard.press("Escape");
    await expect(opener).toBeFocused();
  }
});

test("evidence screenshots: warning state, comparison state, dictation in progress, signed", async ({ page }) => {
  await open(page, SIZES[0]);
  await page.getByRole("button", { name: "Show source for optic nerve od" }).click();
  await page.screenshot({ path: `${OUT}/state-warning-review-item.png` });
  await page.getByRole("button", { name: "Compare with prior" }).click();
  await expect(page.getByTestId("imaging-viewer")).toBeVisible();
  await page.screenshot({ path: `${OUT}/state-comparison-imaging.png` });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Open chart" }).click();
  await page.screenshot({ path: `${OUT}/state-chart-drawer.png` });
  await page.keyboard.press("Escape");
  await resetToStart(page);
  await page.getByRole("button", { name: "Start dictation" }).click();
  await expect(page.getByTestId("dictation").locator(".seg.prov")).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT}/state-dictation-provisional.png` });
  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(page.getByTestId("dictation").getByText("Repeat the visual field")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Finish" }).click();
  await draftReady(page);
  await page.getByRole("button", { name: "Keep 6 months" }).click();
  await page.getByRole("button", { name: "Review & sign" }).click();
  await page.screenshot({ path: `${OUT}/state-sign-dialog.png` });
  await page.getByRole("button", { name: "Simulate signature" }).click();
  await expect(page.getByTestId("signed-banner")).toBeVisible();
  await page.screenshot({ path: `${OUT}/state-signed.png` });
});
