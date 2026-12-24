// A browser keeps the last pages in memory and puts them back, patient and all, when someone presses Back, also after
// signing out on a shared computer. So a page that leaves the screen is covered first, and uncovered only once the
// server has said that the SAME person is still signed in. What they had typed is still there then. Anyone else gets a
// fresh page, and nobody signed in gets the sign-in page (api() goes there). While the server cannot be reached it stays covered.
import { api, claim, DEMO } from "./api";

export function coverRestored() {
  if (DEMO) return;   // made-up patients, no accounts
  const root = document.documentElement;
  let user: string | null = null;   // who was signed in when the page left the screen (nobody, after "Sign out")
  const leave = (e: PageTransitionEvent) => { if (e.persisted) { user = claim("sub"); root.dataset.covered = "Checking who is signed in…"; } };
  // a request on a dead connection (a laptop waking up) can hang for minutes: after 10 s it counts as "cannot be reached"
  const late = () => new Promise<never>((_, no) => setTimeout(() => no(new Error("no answer")), 10000));
  // the page's shortcuts listen on the window and would still work on what nobody can see
  const keys = (e: KeyboardEvent) => { if (root.dataset.covered) { e.stopImmediatePropagation(); if (!e.ctrlKey && !e.metaKey && !e.altKey) e.preventDefault(); } };
  const back = async (e: PageTransitionEvent) => {
    if (!e.persisted) return;
    for (;;) {
      try {
        if ((await Promise.race([api<{ user_id: string }>("/auth/me", { once: true }), late()])).user_id !== user) return location.reload();
        delete root.dataset.covered;
        return;
      } catch {
        root.dataset.covered = "The server cannot be reached. This page is shown again as soon as it answers.";
        await new Promise((r) => setTimeout(r, 3000));
      }
    }
  };
  addEventListener("pagehide", leave);
  addEventListener("pageshow", back);
  addEventListener("keydown", keys, true);
  return () => { removeEventListener("pagehide", leave); removeEventListener("pageshow", back); removeEventListener("keydown", keys, true); };
}
