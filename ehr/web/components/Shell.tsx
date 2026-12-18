"use client";
// Frame for every signed-in page (patterns from Mobbin: Heidi, Front, Wrike):
// - left sidebar with the role's areas only, each with a live count (patients ready, open tasks),
//   so the doctor sees "what is waiting for me" without opening anything; on narrow screens it
//   becomes a bottom tab bar (iPad portrait / phone);
// - one search box (Ctrl K or "/" from anywhere): patients by name or DOB, today's visits, pages;
// - 2026-12-18 redesign ("Focus + Paper", from Linear / Notion on Mobbin): under the menu, today's patients as a
//   timeline (time, name, reason, status dot; the open one dark), J / K jump to the next / previous one.
import { useEffect, useRef, useState } from "react";
import { api, BASE, DEMO, go, link, NAV, signOut, type Role } from "@/lib/api";

// Small line icon (24 px grid, stroke only), hand-drawn so there is no icon dependency. Menu items use a plain outlined square, as in the mockup.
const ICON: Record<string, string> = {
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
};
export const Icon = ({ d, size = 20 }: { d: string; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICON[d] ?? d} /></svg>
);

const ROLE_NAME: Record<Role, string> = { provider: "Provider", technician: "Technician", frontdesk: "Front desk", biller: "Biller", admin: "Admin" };
// "Dr. Demo Provider" -> "DP": first letters of the first two words after a title.
const initials = (n: string) => n.replace(/^(Dr|Mr|Ms|Mrs)\.?\s+/i, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const ready = (e: any) => !["signed", "billed"].includes(e.status) && !!e.intake_done_at;
const waiting = (e: any) => !["signed", "billed"].includes(e.status) && !e.intake_done_at;

// crumb: the grey line above the white sheet (defaults to the page title or the menu name); right: small status at its end.
export function Shell({ title, children, wide, crumb, right }: { title?: string; children: React.ReactNode; wide?: boolean; crumb?: React.ReactNode; right?: React.ReactNode }) {
  const [me, setMe] = useState<Role | null>(null);
  const [name, setName] = useState("");
  const [here, setHere] = useState("");
  const [count, setCount] = useState<Record<string, number>>({});
  const [find, setFind] = useState(false);
  const [encs, setEncs] = useState<any[]>([]);
  // "checking": asking the server; "down": the server could not say whether the session is valid (outage, network,
  // timeout): no page content is shown and nobody is signed out; "ok": the server confirmed it.
  const [state, setState] = useState<"checking" | "down" | "ok">("checking");
  const [trying, setTrying] = useState(false);
  // Every page load asks the server (/auth/me): a token in this tab only says who it was issued to, not whether the
  // session is still open or the role still the user's. api() handles the answers: 401 -> one refresh through the
  // refresh cookie (a new tab has no access token yet) -> retry; a refusal from the server sends the tab to sign-in
  // (that promise never settles); 503, network failure or no answer throws, which here means "down".
  const verify = async (): Promise<Role | null> => {
    try {
      const r = await api<{ role: Role; full_name?: string | null }>("/auth/me");
      setName(r.full_name ?? "");
      return r.role;
    } catch {
      return null;
    }
  };
  const retry = async () => {
    if (trying) return;
    setTrying(true);
    const r = await verify();
    setTrying(false);
    if (r) location.reload();   // reload, so the page loads its data with the confirmed session
  };
  useEffect(() => {
    if (state !== "down") return;
    addEventListener("online", retry);
    return () => removeEventListener("online", retry);
  });
  useEffect(() => {
    let t: ReturnType<typeof setInterval> | undefined;
    setHere(location.pathname.replace(BASE, "").replace(/\/$/, ""));
    (async () => {
      const r = await verify();
      if (!r) return setState("down");
      setMe(r);
      setState("ok");
      // Counts on the sidebar: what is waiting for THIS role. Refreshed every 20 s, as background requests (a screen
      // left open does not keep the session alive).
      const load = () => Promise.all([
        NAV[r].some(([h]) => h === "/worklist") ? api<any[]>("/encounters", { background: true }).catch(() => []) : Promise.resolve([]),
        api<any[]>("/tasks", { background: true }).catch(() => []),
      ]).then(([encs, tasks]) => (setEncs(encs), setCount({ "/worklist": encs.filter(r === "technician" ? waiting : ready).length, "/tasks": tasks.length })));
      load();
      t = setInterval(load, 20000);
    })();
    const key = (e: KeyboardEvent) => {
      const typing = /INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName);
      if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); setFind(true); }
      else if ((e.key === "j" || e.key === "k") && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) jump.current(e.key === "j" ? 1 : -1);
    };
    addEventListener("keydown", key);
    return () => { if (t) clearInterval(t); removeEventListener("keydown", key); };
  }, []);

  // Today's visits for the sidebar, in check-in order. A technician opens the intake screen of an unsigned visit.
  const tech = me === "technician";
  const today = [...encs].sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  const openId = typeof window === "undefined" ? "" : new URLSearchParams(location.search).get("id") ?? "";
  const pathOf = (e: any) => (tech && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id;
  const jump = useRef<(d: number) => void>(() => {});
  jump.current = (d) => {
    if (!today.length) return;
    const n = today.findIndex((e) => e.encounter_id === openId);
    const k = n < 0 ? (d > 0 ? 0 : today.length - 1) : n + d;
    if (k >= 0 && k < today.length) go(pathOf(today[k]));
  };
  const time = (s: string) => (s ? new Date(s).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).replace(/\s?[AP]M$/i, "") : "");
  const dotOf = (e: any) => (["signed", "billed"].includes(e.status) ? "done" : e.intake_done_at ? "ready" : "intake");
  // the red "now" line goes before the first visit checked in after this moment
  const nowAt = today.findIndex((e) => new Date(e.created_at).getTime() > Date.now());
  const stateOf = (e: any) => (["signed", "billed"].includes(e.status) ? "signed" : e.intake_done_at ? "ready for doctor" : "in intake");

  return (
    <div className="app">
      <nav className="side" aria-label="Main">
        <b className="brand"><span className="logo" aria-hidden="true" />Aetheris Eye Clinic</b>
        <button className="find" onClick={() => setFind(true)}><Icon d="search" size={14} /> <span>Search or jump to…</span> <kbd>Ctrl K</kbd></button>
        {me && NAV[me].map(([href, label]) => (
          <a key={href} href={link(href)} className={here === href ? "on" : ""} aria-current={here === href ? "page" : undefined}>
            <i className="sq" aria-hidden="true" /> <span>{label}</span>{count[href] ? <em aria-label={`${count[href]} waiting`}>{count[href]}</em> : null}
          </a>
        ))}
        {today.length > 0 && (
          <div className="day" aria-label="Today's patients">
            <div className="dayh"><b>{new Date().toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</b>
              <span>{today.length} visit{today.length === 1 ? "" : "s"}</span><kbd title="next / previous patient">J / K</kbd></div>
            {today.map((e, n) => (
              <div key={e.encounter_id}>
                {n === nowAt && <div className="nowline" aria-hidden="true">{time(new Date().toISOString())}</div>}
                <a href={link(pathOf(e))} className={"slot " + (e.encounter_id === openId ? "cur" : dotOf(e) === "done" ? "done" : "")}
                  aria-current={e.encounter_id === openId ? "page" : undefined}>
                  <span className="tm">{time(e.created_at)}</span>
                  <span><b>{e.last_name}, {e.first_name}</b><small>{[e.chief_complaint, stateOf(e)].filter(Boolean).join(" · ")}</small></span>
                  <i className={"sdot " + dotOf(e)} title={stateOf(e)} aria-label={stateOf(e)} />
                </a>
              </div>
            ))}
          </div>
        )}
        <span className="grow" />
        <div className="who">
          {me && <span className="me" title={ROLE_NAME[me]}><span className="av" aria-hidden="true">{initials(name) || me.slice(0, 2)}</span>
            <span>{name || ROLE_NAME[me]}</span>{name && <span className="sr"> · {ROLE_NAME[me]}</span>}</span>}
          <span className="whoacts">
            {DEMO && <button className="link demo-reset" onClick={() => confirm("Reset the demo to its starting patients?") && (localStorage.removeItem("aetheris-demo-v2"), location.reload())}>Reset demo</button>}
            {!DEMO && <a href={link("/sessions")} className={here === "/sessions" ? "on" : ""}>Sessions</a>}
            <button className="link" onClick={() => signOut()}>Sign out</button>
          </span>
        </div>
      </nav>
      <div className="pane">
        <div className="topbar"><span className="crumb">{crumb ?? <b>{title ?? (me && NAV[me].find(([h]) => h === here)?.[1]) ?? ""}</b>}</span>{right && <span className="tr">{right}</span>}</div>
        <main className={wide ? "wide" : ""}>
          {state === "ok" ? <>{title && <h1>{title}</h1>}{children}</> : state === "checking" ? (
            <p className="muted" role="status">Checking your session…</p>
          ) : (
            <div className="msg bad" role="alert">
              <p><b>Cannot reach the server to check your session.</b> You are still signed in; nothing is shown until the
                session is confirmed. Check the connection and try again.</p>
              <button onClick={retry} disabled={trying}>{trying ? "Checking…" : "Try again"}</button>
            </div>
          )}
        </main>
      </div>
      {find && me && <Find me={me} close={() => setFind(false)} />}
    </div>
  );
}

// The Ctrl K box. Typing a name ("doe", "doe, ja") or a DOB (1950-03-14) finds patients; today's
// visits and the role's pages match by name. Arrow keys + Enter, Esc closes.
function Find({ me, close }: { me: Role; close: () => void }) {
  const [q, setQ] = useState("");
  const [encs, setEncs] = useState<any[]>([]);
  const [pts, setPts] = useState<any[]>([]);
  const [i, setI] = useState(0);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => { box.current?.focus(); api<any[]>("/encounters").then(setEncs).catch(() => {}); }, []);
  useEffect(() => {
    if (!q.trim()) return setPts([]);
    const t = setTimeout(() => api<any[]>(`/patients?q=${encodeURIComponent(q)}`).then(setPts).catch(() => setPts([])), 150);
    return () => clearTimeout(t);
  }, [q]);
  const s = q.trim().toLowerCase();
  const visitPath = (e: any) => (me === "technician" && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id;
  const items: { group: string; label: string; sub?: string; path: string }[] = [
    ...encs.filter((e) => !["signed", "billed"].includes(e.status) && (!s || `${e.last_name}, ${e.first_name}`.toLowerCase().includes(s)))
      .slice(0, 6).map((e) => ({ group: "Today's visits", label: `${e.last_name}, ${e.first_name}`, sub: e.chief_complaint ?? "", path: visitPath(e) })),
    ...pts.slice(0, 8).map((p) => ({ group: "Patients", label: `${p.last_name}, ${p.first_name}`, sub: `DOB ${p.dob}`, path: `/patient?id=${p.patient_id}` })),
    ...NAV[me].filter(([, l]) => !s || l.toLowerCase().includes(s)).map(([h, l]) => ({ group: "Go to", label: l, path: h })),
  ];
  const pick = (n: number) => items[n] && go(items[n].path);
  return (
    <div className="scrim" onClick={close}>
      <div className="palette" role="dialog" aria-label="Search" onClick={(e) => e.stopPropagation()}>
        <div className="row"><Icon d="search" />
          <input ref={box} value={q} placeholder="Patient name, DOB (YYYY-MM-DD) or page" aria-label="Search"
            onChange={(e) => { setQ(e.target.value); setI(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") close();
              if (e.key === "ArrowDown") { e.preventDefault(); setI((i + 1) % Math.max(items.length, 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((i - 1 + items.length) % Math.max(items.length, 1)); }
              if (e.key === "Enter") pick(i);
            }} /><kbd>esc</kbd>
        </div>
        <div className="results" role="listbox">
          {items.length === 0 && <p className="muted">{s ? "No match. Patients are found by last name, \"last, first\" or date of birth." : "Type to search."}</p>}
          {items.map((it, n) => (
            <div key={it.group + it.path}>
              {(n === 0 || items[n - 1].group !== it.group) && <h3>{it.group}</h3>}
              <button role="option" aria-selected={n === i} className={n === i ? "on" : ""} onMouseEnter={() => setI(n)} onClick={() => pick(n)}>
                {it.group !== "Go to" ? <span className="pav sm" aria-hidden="true">{it.label.split(", ").reverse().map((x) => x[0]).join("")}</span> : <span className="muted">→</span>}
                <span><b>{it.label}</b> {it.sub && <span className="muted sm">· {it.sub}</span>}</span>
                {n === i && <kbd className="go">↵ open</kbd>}
              </button>
            </div>
          ))}
        </div>
        <p className="muted hint"><span>↑↓ move</span><span>↵ open</span><span>esc close</span><span style={{ marginLeft: "auto" }}>type a DOB as YYYY-MM-DD</span></p>
      </div>
    </div>
  );
}

export function Msg({ m }: { m: { text: string; cls: string } | null }) {
  return m ? <p className={"msg " + m.cls} role={m.cls === "bad" ? "alert" : "status"}>{m.text}</p> : null;
}

export const EYE = (e?: string | null) => (e && e !== "NA" ? <span className="eye">{e}</span> : null);
export const day = (s?: string | null) => (s ? String(s).slice(0, 10) : "");
