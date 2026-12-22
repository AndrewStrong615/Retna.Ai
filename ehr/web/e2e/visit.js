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

module.exports = { visitScreen };
