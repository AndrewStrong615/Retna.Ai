// Screenshots of the cross-window states (written to $SHOT_DIR, outside Git). `npm run shots` also runs responsive.spec.ts.
import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";

const OUT = process.env.SHOT_DIR ?? "/tmp/aetheris-encounter-shots";
mkdirSync(OUT, { recursive: true });

for (const [name, vp] of [["desktop-1568x1003", { width: 1568, height: 1003 }], ["ipad-landscape-1194x834", { width: 1194, height: 834 }], ["ipad-portrait-834x1194", { width: 834, height: 1194 }]] as const) {
  test(`conflict and signed states, ${name}`, async ({ context }) => {
    const a = await context.newPage(); const b = await context.newPage();
    for (const p of [a, b]) await p.setViewportSize(vp);
    await a.goto("/"); await a.getByRole("button", { name: "Keep 6 months" }).click();
    await a.getByRole("button", { name: "Save & exit" }).click(); await a.getByRole("button", { name: "Resume encounter" }).click();
    await b.goto("/"); await expect(b.getByTestId("reason")).toContainText("Ready to review and sign");
    await b.getByLabel("OD Cornea").fill("Trace edema");
    await a.getByRole("button", { name: "Review & sign" }).click({ force: true });
    await a.getByRole("button", { name: "Simulate signature" }).click();
    await expect(a.getByTestId("signed-banner")).toBeVisible();
    await a.screenshot({ path: `${OUT}/signed-${name}.png` });
    await expect(b.getByTestId("conflict")).toBeVisible();
    await b.screenshot({ path: `${OUT}/conflict-signed-elsewhere-${name}.png` });
    await b.getByRole("button", { name: "Load signed record" }).click();
    await expect(b.getByTestId("rescued")).toBeVisible();
    await b.screenshot({ path: `${OUT}/conflict-loaded-with-rescued-${name}.png` });
  });
}
test("conflict: updated in another window, desktop", async ({ context }) => {
  const a = await context.newPage(); const b = await context.newPage();
  for (const p of [a, b]) await p.setViewportSize({ width: 1568, height: 1003 });
  await a.goto("/"); await a.getByRole("button", { name: "Keep 6 months" }).click();
  await a.getByRole("button", { name: "Save & exit" }).click(); await a.getByRole("button", { name: "Resume encounter" }).click();
  await b.goto("/"); await expect(b.getByTestId("reason")).toContainText("Ready to review and sign");
  await a.getByLabel("OD Cornea").fill("A wording"); await a.getByRole("button", { name: "Save & exit" }).click();
  await expect(b.getByTestId("conflict")).toBeVisible();
  await b.screenshot({ path: `${OUT}/conflict-updated-elsewhere-desktop-1568x1003.png` });
});
