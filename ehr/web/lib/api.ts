// Tiny fetch wrapper. The access token lives in sessionStorage (gone when the tab
// closes) and expires after 15 minutes on the server.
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

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; auth?: string } = {}): Promise<T> {
  const bearer = opts.auth ?? token();
  if (DEMO) return demoApi(path, opts.method ?? (opts.body ? "POST" : "GET"), opts.body, bearer).catch((e) => {
    if (e.message === "not signed in" && location.pathname !== BASE + "/") go("/");
    throw e;
  });
  const res = await fetch("/api" + path, {
    method: opts.method ?? (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && !opts.auth && typeof window !== "undefined" && location.pathname !== BASE + "/") {
    sessionStorage.removeItem("token");
    go("/");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    throw Object.assign(new Error(typeof d === "string" ? d : d?.problems?.join("; ") ?? JSON.stringify(d ?? res.statusText)),
      { status: res.status, detail: d });
  }
  return data as T;
}
