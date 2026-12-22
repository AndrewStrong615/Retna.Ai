#!/usr/bin/env bash
# Playwright's Chromium for the GitHub checks, into /tmp/pw (extra npm packages as arguments). The runner already has the
# system libraries a browser needs (Chrome is installed on it); they are fetched only if Chromium does not start, because
# the Ubuntu mirror sometimes takes eight minutes for them.
set -euo pipefail
npm i --prefix /tmp/pw playwright@1.63.0 "$@"
/tmp/pw/node_modules/.bin/playwright install chromium
start() { NODE_PATH=/tmp/pw/node_modules node -e "require('playwright').chromium.launch().then((b) => b.close())"; }
start || { /tmp/pw/node_modules/.bin/playwright install-deps chromium; start; }
