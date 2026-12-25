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

module.exports = { visitScreen, windowReady, noteSaved, pressSign };
