// Tiny fetch wrapper. The access token lives in sessionStorage (gone when the tab
// closes) and expires after 15 minutes on the server.
export type Role = "provider" | "technician" | "biller" | "admin";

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
  const res = await fetch("/api" + path, {
    method: opts.method ?? (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && !opts.auth && typeof window !== "undefined" && location.pathname !== "/") {
    sessionStorage.removeItem("token");
    location.href = "/";
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    throw new Error(typeof d === "string" ? d : d?.problems?.join("; ") ?? JSON.stringify(d ?? res.statusText));
  }
  return data as T;
}
