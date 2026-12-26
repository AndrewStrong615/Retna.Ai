// Which visit screen did this build open? The e2e scripts that drive /visit work on both: the new physician workspace and the classic screen
// (lib/encounter/flag.ts). A build that was asked for one of them (NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 or 0, the same variable the build reads) and
// opens the other is a failure, so a script can never pass on the wrong screen.
const asked = { 1: 'workspace', 0: 'classic' }[process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE];

async function visitScreen(page) {
  await page.waitForSelector('[data-testid=workspace], .card.banner');
  const is = await page.locator('[data-testid=workspace]').count() ? 'workspace' : 'classic';
  if (asked && is !== asked) throw new Error(`FAILED: this build was asked for the ${asked} visit screen and opened the ${is} one`);
  return is;
}

// The signing window is open and takes presses. A list that comes late (over 0.3 s, a busy test machine) makes the window ignore presses for 0.7 s,
// so that a finger already on its way does not hit something new (Actions.tsx, openFrom). A script presses in the very moment a button is there.
async function windowReady(page) {
  await page.waitForSelector('[data-testid=confirm-sign][aria-disabled=false]');
  await page.waitForTimeout(800);
}

// A new note is saved a moment after it stands there, and for that tenth of a second "Review & sign" is off: a script that presses it in between presses nothing.
async function noteSaved(page) {
  await page.waitForSelector('[data-testid=save-state][data-s=saved]');
  await page.waitForSelector('[data-testid=ready]');
}

// Press Sign in it the way a person does.
async function pressSign(page) {
  await windowReady(page);
  await page.click('[data-testid=confirm-sign]');
}

// The visit assistant (built in only with NEXT_PUBLIC_ASSISTANT=1) and the dictation are one thing: one button turns it on and opens the one microphone, which is closed again here
// (a script that dictates presses `dict-toggle` itself). Whether answers are read aloud is an item of the menu in its line.
async function assistant(page, want) {
  const at = page.getByTestId('assistant'), mode = () => at.getAttribute('data-mode'), mic = page.getByTestId('dict-toggle'); await at.waitFor();
  if (want === 'off') { if (await mode() !== 'off') { await inMenu(page, 'assistant-menu', 'assistant-off'); await page.waitForTimeout(500); } }      // (a second press within half a second is a double click)
  else {
    if (await mode() === 'off') { const was = /^Stop/.test(await mic.innerText()); await page.getByTestId('assistant-on').click(); if (!was) await micOff(page); }
    if (await mode() !== want) await inMenu(page, 'assistant-menu', 'assistant-sound'); await page.keyboard.press('Escape'); }
  if (await mode() !== want) throw new Error(`FAILED: the assistant is ${await mode()}, not ${want}`);
}
async function micOff(page) {
  const mic = page.getByTestId('dict-toggle'); await page.waitForTimeout(600);      // a double click is one press
  if (/^Stop/.test(await mic.innerText())) await mic.click({ timeout: 3000 }).catch(() => {});      // no microphone in this browser: it has gone back by itself
  await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 90000 });
  await page.waitForTimeout(500);      // Start pressed right behind Stop would be the second half of a double click
}
// The part below its line: questions to press, the last answer, what was asked before.
async function assistantOpen(page) { if (!await page.locator('.askdrop .quick').count()) await page.getByTestId('ask-box').click(); await page.locator('.askdrop .quick').waitFor(); }
// A question that has a short answer: the entries below it stand behind "Show where this stands".
async function unfold(page) { const at = page.locator('[data-testid=found-more]:not([open]) > summary'); if (await at.count()) await at.click(); }
// What is needed rarely stands in a menu (components/encounter/Menu.tsx): press the menu's button, then the item. On the old visit screen the same button stands on the page itself.
async function inMenu(page, name, item) {
  await page.locator(`[data-testid=${name}], [data-testid=${item}]`).first().waitFor();
  if (!await page.getByTestId(item).count()) await page.getByTestId(name).click();
  await page.getByTestId(item).click();
}
// what stands in a menu, without pressing any of it
async function menuItems(page, name) { await page.getByTestId(name).click(); const all = await page.locator('[data-menu] [role^=menuitem]').evaluateAll((e) => e.map((x) => ({ id: x.dataset.testid, text: x.innerText, off: !!x.disabled, on: x.getAttribute('aria-checked') }))); await page.keyboard.press('Escape'); return all; }

module.exports = { visitScreen, windowReady, noteSaved, pressSign, assistant, assistantOpen, micOff, inMenu, menuItems, unfold };
