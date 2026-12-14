// One holder at a time across every tab of this site, for the refresh-token rotation (lib/api.ts refreshSession).
//
// Why it matters: the refresh token is a shared HttpOnly cookie and the server treats a token presented twice as theft
// (it ends the session). If two tabs sent the same cookie at once, the second would sign the person out. So exactly
// one tab may have a refresh in flight; the others wait and then send the cookie the first one received.
//
// How exclusivity is guaranteed:
// - Web Locks (navigator.locks), where the browser has it: an exclusive lock the browser itself grants to one tab at a
//   time and releases when the holder finishes, closes or crashes.
// - Otherwise an IndexedDB lease. Taking it is ONE readwrite transaction that reads the lease record and, only if it is
//   absent or expired, writes this tab's id and an expiry. IndexedDB runs readwrite transactions on the same object
//   store one after another, across all tabs and connections of the origin (IndexedDB spec, "transaction scheduling"),
//   so this read-then-write is atomic: two tabs can never both see "free" and both write. (The old localStorage version
//   relied on a delay instead, which is not a guarantee.)
// - A lease expires (LEASE_MS), so a tab that crashed or froze while holding it cannot block the others for long. The
//   holder therefore asks `left()` (time remaining on ITS lease, re-read in a transaction) right before it sends the
//   refresh and gives its request a timeout that ends before the lease does; a tab that resumes after its lease ran
//   out sees 0 and sends nothing.
// - Nothing secret is stored: the lease record is {id: random tab id, until: time}. The refresh token never leaves its
//   HttpOnly cookie.
// - If neither mechanism works (IndexedDB refused, e.g. some private modes), or the lock is not obtained within WAIT_MS,
//   `exclusive` returns null without running fn: the caller treats that as "cannot verify now, try again", never as
//   permission to send.

export const LEASE_MS = 15000;
export const WAIT_MS = 30000;
const DB = "aetheris-coordination";
const STORE = "locks";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Lease = { id: string; until: number };
// left(): milliseconds this holder can still count on (Infinity with Web Locks, 0 once the lease is lost).
export type Holder = { left: () => Promise<number> };

let dbp: Promise<IDBDatabase> | null = null;
function open(): Promise<IDBDatabase> {
  dbp ??= new Promise<IDBDatabase>((ok, fail) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => ok(req.result);
    req.onerror = () => fail(req.error);
    req.onblocked = () => fail(new Error("blocked"));
  }).catch((e) => { dbp = null; throw e; });
  return dbp;
}

// Run `step` on the lease record inside one transaction; resolves with its result once the transaction COMMITTED.
async function tx<T>(key: string, mode: IDBTransactionMode, step: (store: IDBObjectStore, cur: Lease | undefined) => T): Promise<T> {
  const db = await open();
  return new Promise<T>((ok, fail) => {
    const t = db.transaction(STORE, mode);
    const store = t.objectStore(STORE);
    let out: T;
    const get = store.get(key);
    get.onsuccess = () => { out = step(store, get.result as Lease | undefined); };
    t.oncomplete = () => ok(out);
    t.onerror = t.onabort = () => fail(t.error ?? new Error("transaction aborted"));
  });
}
async function withLease<T>(key: string, fn: (h: Holder) => Promise<T>): Promise<T | null> {
  const me = (crypto.randomUUID?.() ?? Math.random().toString(36).slice(2)) + "";
  const giveUp = Date.now() + WAIT_MS;
  let delay = 50;
  for (;;) {
    const got = await tx(key, "readwrite", (store, cur) => {
      if (cur && cur.until > Date.now()) return false;
      store.put({ id: me, until: Date.now() + LEASE_MS } as Lease, key);
      return true;
    });
    if (got) break;
    if (Date.now() + delay > giveUp) return null;
    await sleep(delay + Math.random() * delay);
    delay = Math.min(delay * 2, 500);
  }
  const left = () => tx(key, "readonly", (_s, cur) => (cur?.id === me ? Math.max(0, cur.until - Date.now()) : 0));
  const release = () => tx(key, "readwrite", (store, cur) => { if (cur?.id === me) store.delete(key); }).catch(() => {});
  addEventListener("pagehide", release);   // closing mid-refresh: free it now (best effort; the lease expires anyway)
  try {
    return await fn({ left });
  } finally {
    removeEventListener("pagehide", release);
    await release();
  }
}

// Run fn while holding the lock `key`; null (fn not run) if the lock could not be obtained safely.
export async function exclusive<T>(key: string, fn: (h: Holder) => Promise<T>): Promise<T | null> {
  if (typeof navigator !== "undefined" && navigator.locks) {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), WAIT_MS);   // a frozen holder must not make us wait forever
    try {
      return (await navigator.locks.request(key, { signal: stop.signal }, async () => {
        clearTimeout(timer);
        return fn({ left: async () => Infinity });
      })) as T;
    } catch (e: any) {
      if (e?.name === "AbortError") return null;
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }
  try {
    return await withLease(key, fn);
  } catch {
    return null;   // IndexedDB unavailable: never fall back to an unguarded refresh
  }
}

// For the real-browser tests (e2e/refresh_real.js), which drive this exact code from several tabs. Exposes nothing
// secret: any script on the page could open the same IndexedDB store anyway.
if (typeof window !== "undefined") (window as any).__aetherisExclusive = exclusive;
