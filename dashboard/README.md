# Aetheris clinic dashboard (demo)

A clinic-side web app (PWA) for the Aetheris handheld: today's scan queue, a two-eye review workspace,
a printable signed report with CPT 92229 billing, referrals, billing/HEDIS and the device fleet.

**Demo only.** Every patient, scan, code and signature is mock data; the retinas are drawn in code
(`src/Retina.tsx`), never real photos. Aetheris is not a cleared medical device. Nothing talks to a
scanner yet: answers use the device's own words (clear / refer / unsure / retake, as in `rig/pi_screen.py`).

    cd dashboard
    npm install
    npm run dev       # http://localhost:5173
    npm run check     # self-check of the mock data and rules (Node >= 22.18)
    npm run build     # static files in dist/ (relative paths: serve from any folder, e.g. the Pi)

Stack: React, TypeScript, Tailwind CSS v4, Lucide icons, Vite. PWA = `public/manifest.webmanifest` +
`public/sw.js` (network first, offline fallback). "Download PDF" opens a report preview; its
"Print / Save as PDF" button uses the browser's print dialog (print CSS keeps only the report sheet).

Files: `src/data.ts` (mock data, `overall()` rule, billing rows), `src/App.tsx` (shell and the five pages),
`src/Detail.tsx` (scan workspace, report and referral modals), `src/Retina.tsx` (drawn fundus, image modes,
heat map), `src/ui.tsx` (badge, modal, buttons), `src/Account.tsx` (demo sign-in / sign-up and the Settings page).

Sign-in is a demo: any email and password work, the profile and preferences are kept in this browser's
localStorage only (no server, no password stored). Replace with a real auth backend before any real patient data.
Live copy: https://andrewstrong615.github.io/Retna.Ai/ (GitHub Pages, published by `.github/workflows/pages.yml`).
