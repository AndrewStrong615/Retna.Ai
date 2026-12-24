// Tiny fetch wrapper.
// Sessions (Phase 0.4): the server keeps the session. The 15-minute access token lives in this tab's sessionStorage;
// the refresh token is an HttpOnly cookie this code never sees. When a request answers 401, the page asks
// /auth/refresh for a new access token ONCE (one refresh at a time across all tabs: lib/tablock.ts) and
// retries the request once; if the refresh is refused (logged out, revoked, idle, expired, disabled) it goes to
// sign-in. Every rule (rotation, reuse, expiry) is enforced by the server; nothing here is a security control.
import { demoApi } from "./demo";
import { askLeave, leaveAnyway, wouldLose } from "./keys";
import { exclusive, type Holder } from "./tablock";

// Public demo build (NEXT_PUBLIC_DEMO=1): no server, a fake backend in the browser (lib/demo.ts).
export const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";
// Set when the site lives under a sub-path (GitHub Pages: /Retna.Ai).
export const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
// The static demo is built with trailing slashes (visit/index.html), so /visit?id=1 becomes /visit/?id=1.
export const link = (path: string) => BASE + (DEMO ? path.replace(/^([^?]*[^/?])(\?|$)/, "$1/$2") : path);
export const go = (path: string) => (location.href = link(path));
export const leaveTo = (path: string) => { if (askLeave()) go(path); };   // a button that leads off a page where something may be unsaved

export type Role = "provider" | "technician" | "frontdesk" | "biller" | "admin";

// Where each role lands after sign-in, and what its top bar shows (brief section 19: role workspaces).
export const HOME: Record<Role, string> = { provider: "/worklist", technician: "/worklist", frontdesk: "/schedule", biller: "/claims", admin: "/schedule" };
export const NAV: Record<Role, [string, string][]> = {
  provider: [["/worklist", "Today"], ["/patients", "Patients"], ["/tasks", "Tasks"]],
  technician: [["/worklist", "Intake"], ["/patients", "Patients"], ["/tasks", "Tasks"]],
  frontdesk: [["/schedule", "Schedule"], ["/patients", "Patients"], ["/tasks", "Tasks"], ["/balances", "Balances"]],
  biller: [["/claims", "Claims"], ["/balances", "Balances"], ["/tasks", "Tasks"], ["/patients", "Patients"]],
  admin: [["/schedule", "Schedule"], ["/worklist", "Today"], ["/patients", "Patients"], ["/tasks", "Tasks"], ["/claims", "Claims"], ["/balances", "Balances"], ["/reports", "Reports"],
    ...(DEMO ? [] : [["/staff", "Staff"] as [string, string]])],   // the demo has no accounts to manage
};
export const errText = (x: any) => (x instanceof Error ? x.message : String(x));
export const qs = (k: string) => (typeof window === "undefined" ? "" : new URLSearchParams(location.search).get(k) ?? "");

export function token() {
  return typeof window === "undefined" ? null : sessionStorage.getItem("token");
}

// what this tab's access token says about its user (never trusted by the server without its own check)
export function claim(k: "role" | "sub"): string | null {
  const t = token();
  if (!t) return null;
  try {
    return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")))[k] ?? null;
  } catch {
    return null;
  }
}
export const role = () => claim("role") as Role | null;

const onLogin = () => typeof window !== "undefined" && location.pathname.replace(/\/$/, "") === BASE;

let refreshing: Promise<boolean | null> | null = null;
const REFRESH_TIMEOUT_MS = 10000;   // a refresh that has not answered by then counts as "server unreachable"
const MARGIN_MS = 3000;             // a refresh must be answered this long before the tab's lease runs out

// The id of the refresh operation in progress (migration 013). A refresh whose answer never arrived (timeout, network,
// a tab suspended past its lease) may still have been carried out by the server; the browser then still holds the old
// cookie. Retrying with the SAME id lets the server recognise its own rotation and hand back the same new token instead
// of treating the old cookie as a replay. The id is kept in localStorage so that whichever tab refreshes next retries
// the same operation, and dropped once an answer was definite (200 or 401). It is not a secret credential: it is
// worthless without the HttpOnly refresh cookie, which JavaScript never sees. Without localStorage, this tab's memory.
const OP_KEY = "aetheris-refresh-op";
let memOp: string | null = null;
function pendingOp(): string {
  let op: string | null = null;
  try { op = localStorage.getItem(OP_KEY); } catch {}
  op ??= memOp ?? btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  memOp = op;
  try { localStorage.setItem(OP_KEY, op); } catch {}
  return op;
}
function opDone(op: string) {
  if (memOp === op) memOp = null;
  try { if (localStorage.getItem(OP_KEY) === op) localStorage.removeItem(OP_KEY); } catch {}
}

// One refresh at a time: every request of this tab that got 401 waits for the same one, and the tabs take turns
// through lib/tablock.ts (Web Locks, or an atomic IndexedDB lease), so the cookie a tab sends is always the one the
// previous holder received: no tab presents a used token, which the server would treat as theft and end the
// session (except the retry of an interrupted operation, which the server recognises by its op id, see above).
// true = this tab has a new access token, false = the session is over (refused, or the cookie belongs to somebody else by now),
// null = no answer (server down, network, timeout) or the tabs could not agree who refreshes: nothing is decided,
// nobody is signed out, and in the last case nothing was sent.
export function refreshSession(): Promise<boolean | null> {
  if (DEMO) return Promise.resolve(!!token());
  if (!refreshing) {
    const run = async ({ left }: Holder) => {
      // A tab frozen after taking the lease may wake after it expired and another tab took over: then send nothing.
      const ms = Math.min(REFRESH_TIMEOUT_MS, (await left()) - MARGIN_MS);
      if (!(ms > 1000)) return null;
      const stop = new AbortController();
      const timer = setTimeout(() => stop.abort(), ms);
      const op = pendingOp();
      try {
        const r = await fetch("/api/auth/refresh", { method: "POST", headers: { "X-Requested-With": "aetheris", "X-Aetheris-Refresh-Op": op }, signal: stop.signal }).catch(() => null);
        if (r?.ok) {
          const body = await r.json().catch(() => null);
          if (!body?.access_token) return null;
          opDone(op);
          // Every tab shares the refresh cookie: if somebody else signed in in another tab, it is theirs now, and this tab must not become them.
          const me = claim("sub");
          sessionStorage.setItem("token", body.access_token);
          if (me && claim("sub") !== me) { sessionStorage.removeItem("token"); return false; }
          return true;
        }
        if (!r || r.status >= 500) return null;   // no definite answer: keep the op id for the retry
        opDone(op);
        sessionStorage.removeItem("token");   // refused (401): the session is over
        return false;
      } finally {
        clearTimeout(timer);
      }
    };
    refreshing = exclusive("aetheris-refresh", run).finally(() => (refreshing = null));
  }
  return refreshing!;
}

// Nobody is signed in any more: the chart leaves the screen at once, whatever is unsaved, and the sign-in page says so when something was.
export function sessionEnded(): Promise<never> {
  sessionStorage.removeItem("token");
  const lost = wouldLose() ? "&lost=1" : "";
  document.documentElement.dataset.covered = "Your session ended.";
  leaveAnyway();
  go("/?ended=1" + lost);
  return new Promise(() => {});   // leaving the page
}

// Ask the server to end this session (or all of the user's sessions), then leave. The server removes the cookie.
// What is on the page and not saved is asked about first, while "no" still keeps everything.
export async function signOut(everywhere = false) {
  if (!askLeave()) return;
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
  leaveAnyway();   // asked above; nobody is signed in any more, so the chart must not stay behind a second question
  go("/");
}

// The words of a refusal: a sentence, an object with a message or a list of problems, or FastAPI's list of fields that do not fit.
export function detailText(d: any): string {
  return typeof d === "string" ? d : d?.message ?? d?.problems?.join("; ") ?? (Array.isArray(d) ? d.map((e: any) => String(e.msg).replace("Value error, ", "")).join("; ") : JSON.stringify(d));
}

// background: a request the page makes on its own (a poll). The server does not count it as the person working, so a
// screen left open does not keep the session alive past the idle timeout.
// raw: a file sent as the request body as it is (imaging uploads), with its Content-Type `type`.
type Opts = { method?: string; body?: unknown; auth?: string; background?: boolean; raw?: Blob; type?: string; headers?: Record<string, string>; signal?: AbortSignal; once?: boolean };   // once: the caller asks again by itself

// Weak wireless. A READ that got no answer, or a server fault (5xx), is asked again by itself, twice within a few seconds; one that stays silent
// is given up instead of hanging. 401, 403, 404, 409 ... are answers: asked once. A SAVE is never sent twice from here, whatever happens: it may
// have arrived, and the pages that save have their own rules for a lost answer (afterLostAnswer). Everything that is not surely a read is a save.
// These POST routes only look something up; backend/tests/test_asked_again.py proves for each that it changes nothing but the access log.
const LOOKS_UP = /^\/(patients\/search|diagnosis-codes|imaging\/instances\/[^/]+\/links|patients\/[^/]+\/calls\/check|encounters\/[^/]+\/(check-meds|medication-list|urgent-check))$/;
const AGAIN_MS = [600, 1800];     // the waits before the second and the third try
const SILENCE_MS = [8000, 16000]; // nothing heard for so long, also in the middle of an answer: this try is over. The first is short (the request itself may have been
                                  // lost), any other long: a busy server may need its time, and must not be asked over and over
const LAST_START_MS = 12000;      // no new try after that, so a dead connection is said after about 25 s
const methodOf = (o: Opts) => o.method ?? (o.body || o.raw ? "POST" : "GET");
const isRead = (path: string, o: Opts) => methodOf(o) === "GET" || (methodOf(o) === "POST" && !o.raw && LOOKS_UP.test(path));
const NO_ANSWER = "The server did not answer. Check the wireless connection.", FAULT = "The server had a problem.";

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  if (DEMO) return demoApi(path, opts.method ?? (opts.body ? "POST" : "GET"), opts.body, opts.auth ?? token()).catch((e) => {
    if (e.message === "not signed in" && location.pathname !== BASE + "/") go("/");
    throw e;
  });
  if (!isRead(path, opts)) return ask<T>(path, opts);
  // every try of one read carries the same number: in the access log they are one look at the chart (audit.py)
  const start = Date.now(), number = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
  for (let n = 0; ; n++) {
    try { return await ask<T>(path, opts, { number, silence: n || opts.once || opts.background ? SILENCE_MS[1] : SILENCE_MS[0] }); }
    catch (x: any) {
      const lost = !x?.status || x.status >= 500;
      if (!lost || x.signIn || opts.once || opts.signal?.aborted || n === AGAIN_MS.length || Date.now() - start > LAST_START_MS) throw x;
      await new Promise((r) => setTimeout(r, AGAIN_MS[n] * (0.75 + Math.random() / 2)));   // not all tablets of a clinic at the same moment
      if (opts.signal?.aborted) throw opts.signal.reason;
    }
  }
}

/** Fetches a read and its whole answer, giving up after `silence` ms without a sign of life. */
async function fetchRead(url: string, init: RequestInit, silence: number): Promise<{ res: Response; data: any }> {
  const stop = new AbortController(), theirs = init.signal, leave = () => stop.abort(theirs!.reason);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const alive = () => { clearTimeout(timer); timer = setTimeout(() => stop.abort(), silence); };
  if (theirs?.aborted) leave(); else theirs?.addEventListener("abort", leave);
  alive();
  try {
    const res = await fetch(url, { ...init, signal: stop.signal });
    alive();
    let text = "";
    if (res.body) for (const from = res.body.getReader(), words = new TextDecoder(); ;) {
      const { done, value } = await from.read();
      if (done) { text += words.decode(); break; }
      alive(); text += words.decode(value, { stream: true });
    }
    let data = null;
    try { data = JSON.parse(text); } catch (x) { if (res.ok) throw x; }   // an answer cut off on its way, or the sign-in page of a guest network, is no answer
    return { res, data };
  } catch {
    if (theirs?.aborted) throw theirs.reason;
    throw new Error(NO_ANSWER);   // without a status, like every request that got no answer
  } finally { clearTimeout(timer); theirs?.removeEventListener("abort", leave); }
}

// One request (and once more after a refreshed sign-in). look: it is a read, see api().
async function ask<T>(path: string, opts: Opts, look?: { number: string; silence: number }, retried = false): Promise<T> {
  const bearer = opts.auth ?? token(), url = "/api" + path;
  const init: RequestInit = {
    method: methodOf(opts),
    headers: { "Content-Type": opts.raw ? opts.type ?? "application/octet-stream" : "application/json", "X-Requested-With": "aetheris",
      ...(opts.background ? { "X-Aetheris-Background": "1" } : {}), ...(look ? { "X-Aetheris-Read": look.number } : {}), ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}), ...(opts.headers ?? {}) },
    body: opts.raw ?? (opts.body ? JSON.stringify(opts.body) : undefined), signal: opts.signal,
  };
  const read = look ? await fetchRead(url, init, look.silence) : null, res = read?.res ?? await fetch(url, init);
  if (res.status === 401 && opts.auth === undefined && typeof window !== "undefined" && !onLogin()) {
    // refused with an older token than the one this tab holds by now (this answer came after a refresh): just ask again
    const newer = !!token() && token() !== bearer;
    const fresh = retried ? false : newer || await refreshSession();
    if (fresh) return ask<T>(path, opts, look, !newer);   // one retry after a refresh; asking again with a newer token does not use it up
    if (fresh === null) throw Object.assign(new Error("The server could not be reached. Try again shortly."), { status: 503, signIn: true });   // the refresh has its own waiting time and rules: asked again by a person only
    return sessionEnded();
  }
  const data = read ? read.data : await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    // Two charts of one person were joined while this page was open: what is being saved goes to the one that stayed, instead of being lost, and what the page reads after that
    // comes from there too (else a payment that was saved looks lost, and is taken twice). Not the changed name or details of a chart (/correct, PATCH): they are looked at
    // beside the other chart's first; not the join itself; and not the chart as a whole, whose page moves to the one that stayed.
    const how = methodOf(opts);
    if (d?.code === "joined" && !opts.raw && !/\/(join|apart|correct)\b/.test(path) && (how === "POST" || how === "GET" && path.startsWith(`/patients/${d.was}/`))) {
      const there = (x: string) => x.replaceAll(d.was, d.joined_into), again = opts.body ? there(JSON.stringify(opts.body)) : undefined;
      if (there(path) !== path || again !== JSON.stringify(opts.body)) return ask<T>(there(path), { ...opts, body: again ? JSON.parse(again) : undefined }, look);
    }
    const said = detailText(d ?? res.statusText);
    throw Object.assign(new Error(look && res.status >= 500 && /^(internal server error|bad gateway|service unavailable|gateway time-?out)?$/i.test(said) ? FAULT : said),
      { status: res.status, detail: d });
  }
  return data as T;
}
