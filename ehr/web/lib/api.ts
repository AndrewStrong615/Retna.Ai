// Tiny fetch wrapper.
// Sessions (Phase 0.4): the server keeps the session. The 15-minute access token lives in this tab's sessionStorage;
// the refresh token is an HttpOnly cookie this code never sees. When a request answers 401, the page asks
// /auth/refresh for a new access token ONCE (one refresh at a time across all tabs: the Web Locks API, or a localStorage lease where it is missing) and
// retries the request once; if the refresh is refused (logged out, revoked, idle, expired, disabled) it goes to
// sign-in. Every rule (rotation, reuse, expiry) is enforced by the server; nothing here is a security control.
import { demoApi } from "./demo";

// Public demo build (NEXT_PUBLIC_DEMO=1): no server, a fake backend in the browser (lib/demo.ts).
export const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";
// Set when the site lives under a sub-path (GitHub Pages: /Retna.Ai).
export const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
// The static demo is built with trailing slashes (visit/index.html), so /visit?id=1 becomes /visit/?id=1.
export const link = (path: string) => BASE + (DEMO ? path.replace(/^([^?]*[^/?])(\?|$)/, "$1/$2") : path);
export const go = (path: string) => (location.href = link(path));

export type Role = "provider" | "technician" | "frontdesk" | "biller" | "admin";

// Where each role lands after sign-in, and what its top bar shows (brief section 19: role workspaces).
export const HOME: Record<Role, string> = { provider: "/worklist", technician: "/worklist", frontdesk: "/schedule", biller: "/claims", admin: "/schedule" };
export const NAV: Record<Role, [string, string][]> = {
  provider: [["/worklist", "Encounters"], ["/patients", "Patients"], ["/tasks", "Tasks"]],
  technician: [["/worklist", "Intake"], ["/patients", "Patients"], ["/tasks", "Tasks"]],
  frontdesk: [["/schedule", "Schedule"], ["/patients", "Patients"], ["/tasks", "Tasks"]],
  biller: [["/claims", "Claims"], ["/tasks", "Tasks"], ["/patients", "Patients"]],
  admin: [["/schedule", "Schedule"], ["/worklist", "Encounters"], ["/patients", "Patients"], ["/claims", "Claims"], ["/reports", "Reports"]],
};
export const errText = (x: any) => (x instanceof Error ? x.message : String(x));
export const qs = (k: string) => (typeof window === "undefined" ? "" : new URLSearchParams(location.search).get(k) ?? "");

export function token() {
  return typeof window === "undefined" ? null : sessionStorage.getItem("token");
}

export function role(): Role | null {
  const t = token();
  if (!t) return null;
  try {
    return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).role;
  } catch {
    return null;
  }
}

const onLogin = () => typeof window !== "undefined" && location.pathname.replace(/\/$/, "") === BASE;

let refreshing: Promise<boolean | null> | null = null;
const REFRESH_TIMEOUT_MS = 10000;   // a refresh that has not answered by then counts as "server unreachable"
const LOCK_KEY = "aetheris-refresh-lock";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// One refresh at a time: every request of this tab that got 401 waits for the same one, and other tabs wait for the
// lock (the cookie they then send is the rotated one, so no tab ever presents a used token, which the server would
// treat as theft and end the session). true = this tab has a new access token, false = the session is over,
// null = the server could not be reached, or the tabs could not agree who refreshes (the session may still be fine:
// no sign-out, and nothing was sent).
export function refreshSession(): Promise<boolean | null> {
  if (DEMO) return Promise.resolve(!!token());
  if (!refreshing) {
    const run = async () => {
      const stop = new AbortController();
      const timer = setTimeout(() => stop.abort(), REFRESH_TIMEOUT_MS);
      try {
        const r = await fetch("/api/auth/refresh", { method: "POST", headers: { "X-Requested-With": "aetheris" }, signal: stop.signal }).catch(() => null);
        if (r?.ok) {
          const body = await r.json().catch(() => null);
          if (!body?.access_token) return null;
          sessionStorage.setItem("token", body.access_token);
          return true;
        }
        if (!r || r.status === 503 || r.status >= 500) return null;
        sessionStorage.removeItem("token");   // refused (401): the session is over
        return false;
      } finally {
        clearTimeout(timer);
      }
    };
    // Web Locks: the browser releases the lock by itself when a tab closes or crashes.
    const p: Promise<boolean | null> = navigator.locks
      ? (navigator.locks.request("aetheris-refresh", run) as unknown as Promise<boolean | null>)
      : storageLock(run);
    refreshing = p.finally(() => (refreshing = null));
  }
  return refreshing!;
}

// Fallback for browsers without Web Locks (older browsers, or a page served over plain http on a LAN address, where
// navigator.locks does not exist): a lease in localStorage, shared by every tab of this site. A tab writes its id
// with an expiry, waits, and refreshes only if its id is still there (if two tabs wrote at the same moment, the
// later write wins and the other keeps waiting). The lease outlives the refresh timeout, so a tab that closes or
// hangs mid-refresh blocks the others for at most LEASE_MS. A tab that cannot get the lease within WAIT_MS does not
// refresh at all (answer null: "try again"), so it never sends a token another tab may be rotating.
const LEASE_MS = REFRESH_TIMEOUT_MS + 5000;
const WAIT_MS = 2 * LEASE_MS;
async function storageLock(run: () => Promise<boolean | null>): Promise<boolean | null> {
  const me = Math.random().toString(36).slice(2) + Date.now().toString(36);
  const read = () => { try { return JSON.parse(localStorage.getItem(LOCK_KEY) ?? "null"); } catch { return null; } };
  const give = () => { if (read()?.id === me) localStorage.removeItem(LOCK_KEY); };
  const giveUp = Date.now() + WAIT_MS;
  for (;;) {
    const held = read();
    if (!held || held.until < Date.now()) {
      localStorage.setItem(LOCK_KEY, JSON.stringify({ id: me, until: Date.now() + LEASE_MS }));
      await sleep(150);   // let a competing tab's write land; the last writer owns the lease
      if (read()?.id === me) break;
    }
    if (Date.now() > giveUp) return null;
    await sleep(100 + Math.random() * 150);
  }
  addEventListener("pagehide", give);   // tab closing mid-refresh: free the lease at once
  try {
    return await run();
  } finally {
    removeEventListener("pagehide", give);
    give();
  }
}

// Ask the server to end this session (or all of the user's sessions), then leave. The server removes the cookie.
export async function signOut(everywhere = false) {
  if (DEMO) { sessionStorage.clear(); go("/"); return; }
  try {
    if (everywhere) await api("/auth/logout-all", { method: "POST" });
    else {
      const t = token();
      const r = await fetch("/api/auth/logout", { method: "POST", headers: { "X-Requested-With": "aetheris", ...(t ? { Authorization: `Bearer ${t}` } : {}) } });
      if (!r.ok) throw new Error("server");
    }
  } catch {
    alert("Signed out on this device, but the server could not be reached to end the session. It ends by itself after the idle timeout.");
  }
  sessionStorage.clear();
  go("/");
}

// background: a request the page makes on its own (a poll). The server does not count it as the person working, so a
// screen left open does not keep the session alive past the idle timeout.
export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; auth?: string; background?: boolean } = {}, retried = false): Promise<T> {
  const bearer = opts.auth ?? token();
  if (DEMO) return demoApi(path, opts.method ?? (opts.body ? "POST" : "GET"), opts.body, bearer).catch((e) => {
    if (e.message === "not signed in" && location.pathname !== BASE + "/") go("/");
    throw e;
  });
  const res = await fetch("/api" + path, {
    method: opts.method ?? (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris",
      ...(opts.background ? { "X-Aetheris-Background": "1" } : {}), ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && opts.auth === undefined && typeof window !== "undefined" && !onLogin()) {
    const fresh = retried ? false : await refreshSession();
    if (fresh) return api<T>(path, opts, true);   // at most one retry per request
    if (fresh === null) throw Object.assign(new Error("The server could not be reached. Try again shortly."), { status: 503 });
    sessionStorage.removeItem("token");
    go("/?ended=1");
    return new Promise<T>(() => {});   // leaving the page
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    throw Object.assign(new Error(typeof d === "string" ? d : d?.problems?.join("; ") ?? JSON.stringify(d ?? res.statusText)),
      { status: res.status, detail: d });
  }
  return data as T;
}
