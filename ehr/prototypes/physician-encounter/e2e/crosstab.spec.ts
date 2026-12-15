// Several windows of the SAME browser context share one storage, like real tabs. Every check reads the PERSISTED record
// (localStorage) as well as the screen. "deaf" windows ignore the `storage` notification, so they exercise the real
// protection (compare-and-set under the Web Lock) instead of the early warning.
import { test as base, expect, type BrowserContext, type Page } from "@playwright/test";
import { withDemo } from "./fixtures";

const LOCK = "aetheris-encounter-store";
type Rec = { encounterId: string; rev: number; phase?: string; tombstone?: boolean; mode?: string; draft?: { fields: Record<string, { value: string | null; source: string }>; review: { id: string; resolution: unknown }[] }; manual?: { iopOd: string; iopOs: string; notObtained: boolean }; scenarios?: Record<string, boolean> };

const test = base.extend<{ problems: string[] }>({
  problems: async ({}, use) => {                                        // eslint-disable-line no-empty-pattern
    const p: string[] = []; await use(p);
    expect(p, "page errors or requests that left 127.0.0.1").toEqual([]);
  },
});

async function tab(ctx: BrowserContext, problems: string[], o: { deaf?: boolean; init?: () => void } = {}): Promise<Page> {
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith("http://127.0.0.1:4312/") && !u.startsWith("data:") && !u.startsWith("blob:")) problems.push(u); });
  if (o.deaf) await page.addInitScript(() => window.addEventListener("storage", (e) => e.stopImmediatePropagation(), true));
  if (o.init) await page.addInitScript(o.init);
  await page.goto("/");
  await expect(page.getByTestId("app")).toBeVisible();
  return page;
}
const stored = (p: Page, patient = "mitchell") => p.evaluate((pt) => {
  const k = Object.keys(localStorage).find((x) => x.startsWith(`aetheris-encounter-preview:v3:${pt}:`));
  return k ? (JSON.parse(localStorage.getItem(k)!) as Rec) : null;
}, patient);
const cornea = (p: Page) => p.getByLabel("OD Cornea");
const saveExit = async (p: Page) => { await p.getByRole("button", { name: "Save & exit" }).click(); };
const saveAndResume = async (p: Page) => { await saveExit(p); await p.getByRole("button", { name: "Resume encounter" }).click(); };
const openSign = async (p: Page) => { await p.getByRole("button", { name: "Review & sign" }).click({ force: true }); await expect(p.getByTestId("sign-dialog")).toBeVisible(); };
const sign = async (p: Page) => { await openSign(p); await p.getByRole("button", { name: "Simulate signature" }).click(); };
/** Sign and wait until the signature is really on screen AND stored. */
const signOk = async (p: Page) => { await sign(p); await expect(p.getByTestId("signed-banner")).toBeVisible(); };
const conflict = (p: Page, kind: string) => expect(p.getByTestId("conflict")).toHaveAttribute("data-kind", kind);

/** Window A resolves the review item and saves; window B then opens the same saved encounter. */
async function twoWindows(ctx: BrowserContext, problems: string[], o: { deafB?: boolean; deafA?: boolean } = {}) {
  const a = await tab(ctx, problems, { deaf: o.deafA });
  await a.getByRole("button", { name: "Keep 6 months" }).click();
  await saveAndResume(a);
  const b = await tab(ctx, problems, { deaf: o.deafB });
  await expect(b.getByTestId("reason")).toContainText("Ready to review and sign");
  const base = await stored(a);
  expect(base?.rev).toBe(1);
  return { a, b, base: base! };
}

test("A. A signs; B (told at once) shows the signed-elsewhere notice and cannot save; the stored record stays signed", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems);
  await signOk(a);
  await expect(a.getByTestId("signed-banner")).toBeVisible();
  const s = await stored(a); expect(s?.phase).toBe("signed"); expect(s?.rev).toBe(2);
  await conflict(b, "signed");
  await expect(b.getByTestId("conflict")).toContainText("This encounter was signed in another window. Your changes were not saved.");
  await expect(b.getByRole("button", { name: "Save & exit" })).toBeDisabled();
  await expect(b.getByTestId("announcer")).toContainText("signed in another window");
  expect(await stored(b)).toEqual(s);
  await a.reload();
  await expect(a.getByTestId("signed-banner")).toBeVisible();
  expect(await stored(a)).toEqual(s);
});

test("A. A signs; B does not hear about it, edits and saves: the save is refused at the write boundary, text is kept, the signed record is untouched", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await signOk(a);
  const s = await stored(a); expect(s?.phase).toBe("signed");
  await expect(b.getByTestId("conflict")).toHaveCount(0);               // B really is unaware
  await cornea(b).fill("Trace edema");
  await saveExit(b);
  await conflict(b, "signed");
  await expect(b.getByTestId("exit-dialog")).toHaveCount(0);
  await expect(b.getByTestId("save-state")).not.toContainText(/^Saved/);
  await expect(cornea(b)).toHaveValue("Trace edema");                   // nothing silently discarded
  expect(await stored(b)).toEqual(s);                                   // byte-for-byte the signed record
  expect((await stored(b))?.draft?.fields.cornea_od.value).toBe("Clear");
  await a.reload();
  await expect(a.getByTestId("signed-banner")).toBeVisible();
  await expect(cornea(a)).toHaveValue("Clear");
  await expect(cornea(a)).toBeDisabled();
});

test("B. A signs; B attempts to sign the same encounter and is refused: B shows no signature", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await signOk(a);
  const s = await stored(a);
  await sign(b);
  await conflict(b, "signed");
  await expect(b.getByTestId("signed-banner")).toHaveCount(0);
  await expect(b.getByTestId("sign-dialog")).toHaveCount(0);
  await expect(b.getByRole("button", { name: "Review & sign" })).toHaveAttribute("aria-disabled", "true");
  expect(await stored(b)).toEqual(s);
});

test("C. A saves a newer draft, B saves an older one: B is refused; Load latest shows A's text and lists B's, never merging", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await cornea(a).fill("A wording");
  await saveAndResume(a);
  const afterA = await stored(a); expect(afterA?.rev).toBe(2);
  await cornea(b).fill("B wording");
  await saveExit(b);
  await conflict(b, "updated");
  await expect(b.getByTestId("conflict")).toContainText("This encounter has been updated in another window. Review the latest version before saving.");
  await expect(b.getByTestId("exit-dialog")).toHaveCount(0);
  await expect(cornea(b)).toHaveValue("B wording");
  expect(await stored(a)).toEqual(afterA);
  await b.getByRole("button", { name: "Load latest version" }).click();
  await expect(cornea(b)).toHaveValue("A wording");
  await expect(b.getByTestId("rescued")).toContainText("B wording");
  await expect(b.getByTestId("conflict")).toHaveCount(0);
  // After loading, B is current again and can save a deliberate change on top.
  await cornea(b).fill("A wording, confirmed by B");
  await saveAndResume(b);
  const final = await stored(b);
  expect(final?.rev).toBe(3); expect(final?.draft?.fields.cornea_od.value).toBe("A wording, confirmed by B");
});

for (let i = 1; i <= 5; i++) {
  test(`D. both windows sign at the same instant (run ${i}/5): exactly one signature, the other gets the conflict`, async ({ context, problems }) => {
    const { a, b } = await twoWindows(context, problems, { deafA: true, deafB: true });
    await openSign(a); await openSign(b);
    const at = Date.now() + 700;
    await Promise.all([a, b].map((p) => p.evaluate((t) => new Promise<void>((res) => setTimeout(() => {
      [...document.querySelectorAll("button")].find((x) => x.textContent?.includes("Simulate signature"))!.click(); res();
    }, Math.max(0, t - Date.now()))), at)));
    await expect.poll(async () => (await a.getByTestId("signed-banner").count()) + (await b.getByTestId("signed-banner").count())).toBe(1);
    const winner = (await a.getByTestId("signed-banner").count()) === 1 ? a : b;
    const loser = winner === a ? b : a;
    await conflict(loser, "signed");
    await expect(loser.getByTestId("signed-banner")).toHaveCount(0);
    const s = await stored(winner);
    expect(s?.phase).toBe("signed"); expect(s?.rev).toBe(2);             // written once: base rev 1 -> 2
    await loser.getByRole("button", { name: "Load signed record" }).click();
    await expect(loser.getByTestId("signed-banner")).toBeVisible();
    expect(await stored(loser)).toEqual(s);
  });
}

test("E. a save still in flight when another window signs is refused when it reaches the lock", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafA: true, deafB: true });
  const holder = await tab(context, problems);
  await holder.evaluate((name) => new Promise<void>((ok) => { void navigator.locks.request(name, () => new Promise<void>((release) => { (window as unknown as { __release: () => void }).__release = release; ok(); })); }), LOCK);
  const pending = () => holder.evaluate(async () => (await navigator.locks.query()).pending?.length ?? 0);
  await openSign(a);
  await a.getByRole("button", { name: "Simulate signature" }).click();   // A's signature waits for the lock first ...
  await expect.poll(pending).toBe(1);
  await cornea(b).fill("late edit");
  await saveExit(b);                                                    // ... then B's save queues behind it
  await expect.poll(pending).toBe(2);
  expect((await stored(holder))?.phase).not.toBe("signed");             // nothing written while the lock is held
  await holder.evaluate(() => (window as unknown as { __release: () => void }).__release());
  await expect(a.getByTestId("signed-banner")).toBeVisible();
  await conflict(b, "signed");
  await expect(b.getByTestId("exit-dialog")).toHaveCount(0);
  const s = await stored(holder);
  expect(s?.phase).toBe("signed"); expect(s?.draft?.fields.cornea_od.value).toBe("Clear");
});

test("F. a signed window ignores dictation controls and late work; the stored record does not change", async ({ context, problems }) => {
  const { a } = await twoWindows(context, problems);
  await signOk(a);
  const s = await stored(a);
  await expect(a.getByRole("button", { name: /dictation/i }).first()).toBeDisabled();
  await a.waitForTimeout(1500);                                          // longer than every simulated delay
  expect(await stored(a)).toEqual(s);
  await expect(a.getByTestId("signed-banner")).toBeVisible();
});

test("G. after a conflict, refreshing both windows leaves both on the one stored record", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await signOk(a);
  await cornea(b).fill("Trace edema"); await saveExit(b);
  await conflict(b, "signed");
  const s = await stored(a);
  await Promise.all([a.reload(), b.reload()]);
  for (const p of [a, b]) { await expect(p.getByTestId("signed-banner")).toBeVisible(); await expect(cornea(p)).toHaveValue("Clear"); }
  expect(await stored(a)).toEqual(s);
});

test("H. switching patient in B while A saves: B's switch writes nothing, and switching back shows A's save", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await withDemo(b, () => b.getByRole("button", { name: "Switch patient" }).click());
  await expect(b.getByRole("heading", { name: "Marcus Okafor" })).toBeVisible();
  await cornea(a).fill("Saved while B was on another patient");
  await saveAndResume(a);
  const afterA = await stored(a); expect(afterA?.rev).toBe(2);
  expect(await stored(b, "okafor")).toBeNull();                          // B wrote nothing for either patient
  await withDemo(b, () => b.getByRole("button", { name: "Switch patient" }).click());
  await expect(b.getByRole("heading", { name: "Eleanor Mitchell" })).toBeVisible();
  await expect(cornea(b)).toHaveValue("Saved while B was on another patient");
  await expect(b.getByTestId("conflict")).toHaveCount(0);
  expect(await stored(b)).toEqual(afterA);
});

test("I. a signed patient and an editable patient stay isolated, in storage and on screen, across windows", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems);
  await signOk(a);
  await a.getByRole("button", { name: "Open next patient" }).click();
  await expect(a.getByRole("heading", { name: "Marcus Okafor" })).toBeVisible();
  const signed = await stored(a); expect(signed?.phase).toBe("signed");
  await a.getByRole("button", { name: "Save & exit" }).click({ force: true }).catch(() => undefined);
  const o = await stored(a, "okafor"); expect(o === null || o.phase !== "signed").toBe(true);
  // Window B (still on Eleanor) is told it is signed elsewhere, Okafor's state never touches her record.
  await conflict(b, "signed");
  expect(await stored(b)).toEqual(signed);
  await a.reload();
  await expect(a.getByRole("heading", { name: /Marcus Okafor|Eleanor Mitchell/ })).toBeVisible();
});

test("J. an explicit demo reset: a window from before the reset cannot bring the old record back", async ({ context, problems }) => {
  const { a, b, base } = await twoWindows(context, problems, { deafB: true });
  await withDemo(a, () => a.getByRole("button", { name: "Reset to start" }).click());
  await expect(a.getByTestId("empty-draft")).toBeVisible();
  const t = await stored(a);
  expect(t?.tombstone).toBe(true); expect(t?.encounterId).not.toBe(base.encounterId); expect(t?.draft).toBeUndefined();
  await cornea(b).fill("Obsolete edit"); await saveExit(b);
  await conflict(b, "reset");
  await expect(cornea(b)).toHaveValue("Obsolete edit");
  expect(await stored(b)).toEqual(t);                                    // still only the reset marker
  await b.reload();
  await expect(b.getByTestId("empty-draft")).toBeVisible();
  expect(await stored(b)).toEqual(t);
});

test("J2. resetting a SIGNED encounter is explicit and complete; the old signed window cannot restore it", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems, { deafB: true });
  await signOk(a);
  await withDemo(b, () => b.getByRole("button", { name: "Reset to start" }).click());
  await expect(b.getByTestId("empty-draft")).toBeVisible();
  const t = await stored(b); expect(t?.tombstone).toBe(true);
  await a.reload();
  await expect(a.getByTestId("signed-banner")).toHaveCount(0);
  await expect(a.getByTestId("empty-draft")).toBeVisible();
});

test("K. missing intake after another window's update: the latest version keeps it missing and keeps the physician's own values", async ({ context, problems }) => {
  const { a, b } = await twoWindows(context, problems);
  await withDemo(a, async () => { await a.getByLabel("Missing technician intake").setChecked(true); });
  await a.getByLabel("IOP OD (mmHg), entered by physician").fill("15");
  await a.getByLabel("IOP OS (mmHg), entered by physician").fill("16");
  await saveAndResume(a);
  const s = await stored(a);
  expect(s?.scenarios?.missingIntake).toBe(true); expect(s?.manual).toMatchObject({ iopOd: "15", iopOs: "16" });
  await conflict(b, "updated");
  await b.getByRole("button", { name: "Load latest version" }).click();
  await expect(b.getByTestId("strip")).toContainText("Not recorded");
  await expect(b.getByLabel("IOP OD (mmHg), entered by physician")).toHaveValue("15");
  await expect(b.getByLabel("IOP OS (mmHg), entered by physician")).toHaveValue("16");
  expect(await stored(b)).toEqual(s);
});

test("L. an unresolved review requirement survives synchronization and still blocks signing", async ({ context, problems }) => {
  const a = await tab(context, problems);
  await saveAndResume(a);                                                // saved with the review item still open
  const s = await stored(a);
  expect(s?.draft?.review.every((r) => r.resolution === null)).toBe(true);
  const b = await tab(context, problems);
  await expect(b.getByTestId("review-count")).toContainText("1");
  await b.getByRole("button", { name: "Review & sign" }).click({ force: true });
  await expect(b.getByTestId("sign-dialog")).toHaveCount(0);
  await b.getByRole("button", { name: "Keep 6 months" }).click();
  await saveAndResume(b);
  await conflict(a, "updated");
  await a.getByRole("button", { name: "Load latest version" }).click();
  await expect(a.getByTestId("reason")).toContainText("Ready to review and sign");
  expect((await stored(a))?.draft?.review.every((r) => r.resolution !== null)).toBe(true);
});

const failWrites = () => {
  const real = Storage.prototype.setItem;
  (window as unknown as { __mode: string }).__mode = "ok";
  Storage.prototype.setItem = function (k: string, v: string) {
    const m = (window as unknown as { __mode: string }).__mode;
    if (m === "throw") throw new DOMException("quota", "QuotaExceededError");
    if (m === "drop") return;                                           // silently interrupted write
    return real.call(this, k, v);
  };
};
for (const mode of ["throw", "drop"]) {
  test(`M. storage ${mode === "throw" ? "quota failure" : "interrupted write"} during signing: nothing is shown as signed and the stored draft stays editable`, async ({ context, problems }) => {
    const a = await tab(context, problems, { init: failWrites });
    await a.getByRole("button", { name: "Keep 6 months" }).click();
    await saveAndResume(a);
    const before = await stored(a); expect(before?.phase).toBe("drafted");
    await a.evaluate((m) => { (window as unknown as { __mode: string }).__mode = m; }, mode);
    await sign(a);
    await expect(a.getByTestId("signed-banner")).toHaveCount(0);
    await expect(a.getByTestId("sign-dialog")).toContainText("NOT stored");
    await expect(a.getByTestId("announcer")).toContainText("NOT stored");
    expect(await stored(a)).toEqual(before);
    await expect(cornea(a)).toBeEnabled();
    // Storage comes back: the same window can sign again, and only now is it signed.
    await a.evaluate(() => { (window as unknown as { __mode: string }).__mode = "ok"; });
    await a.getByRole("button", { name: "Simulate signature" }).click();
    await expect(a.getByTestId("signed-banner")).toBeVisible();
    expect((await stored(a))?.phase).toBe("signed");
  });
}

test("M2. unavailable browser storage: the app opens, says nothing is saved, and never shows a save or a signature", async ({ context, problems }) => {
  const a = await tab(context, problems, { init: () => { Object.defineProperty(window, "localStorage", { get() { throw new DOMException("denied", "SecurityError"); } }); } });
  await a.getByRole("button", { name: "Keep 6 months" }).click();
  await saveExit(a);
  await expect(a.getByTestId("save-state")).toContainText("Save failed");
  await expect(a.getByTestId("exit-dialog")).toHaveCount(0);
  await a.getByRole("button", { name: "Retry" }).click();
  await expect(a.getByTestId("save-state")).toContainText("Save failed");
  await expect(cornea(a)).toBeEnabled();
});

test("M3. no Web Locks in this browser: saving and signing are refused with an explanation, work stays on screen", async ({ context, problems }) => {
  const a = await tab(context, problems, { init: () => { Object.defineProperty(navigator, "locks", { value: undefined }); } });
  await a.getByRole("button", { name: "Keep 6 months" }).click();
  await cornea(a).fill("Trace edema");
  await saveExit(a);
  await expect(a.getByTestId("save-state")).toContainText("Save failed");
  await expect(a.getByTestId("reason")).toContainText("last save failed");
  await sign(a).catch(() => undefined);
  await expect(a.getByTestId("signed-banner")).toHaveCount(0);
  await expect(cornea(a)).toHaveValue("Trace edema");
  expect(await stored(a)).toBeNull();
});

test("M4. a corrupted stored record is never written over silently by a stale window and opens as empty with a notice", async ({ context, problems }) => {
  const a = await tab(context, problems);
  await saveAndResume(a);
  await a.evaluate(() => { for (const k of Object.keys(localStorage)) localStorage.setItem(k, "{broken"); });
  await a.waitForTimeout(100);
  await cornea(a).fill("after corruption"); await saveExit(a);
  await expect(a.getByTestId("conflict")).toBeVisible();                 // it existed (rev 1), now unreadable: refused, not overwritten
  expect(await a.evaluate(() => Object.values(localStorage).some((v) => v === "{broken"))).toBe(true);
  await a.reload();
  await expect(a.getByTestId("notice")).toBeVisible();
  await expect(a.getByTestId("empty-draft")).toBeVisible();
});
