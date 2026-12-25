"use client";
// Frame for every signed-in page (patterns from Mobbin: Heidi, Front, Wrike):
// - left sidebar with the role's areas only, each with a live count (patients ready, open tasks),
//   so the doctor sees "what is waiting for me" without opening anything; on narrow screens it
//   becomes a bottom tab bar (iPad portrait / phone);
// - one search box (Ctrl K or "/" from anywhere): patients by name, phone or birthday, today's visits, pages;
// - 2026-12-18 redesign ("Focus + Paper", from Linear / Notion on Mobbin): under the menu, today's patients as a
//   timeline (time, name, reason, status dot; the open one dark), J / K jump to the next / previous one.
import { useEffect, useRef, useState } from "react";
import { KEY } from "@/lib/demo";
import { clock, minsSince, span } from "@/lib/time";
import { api, BASE, DEMO, go, link, NAV, signOut, type Role } from "@/lib/api";
import { byPatient } from "@/lib/late";
import { coverRestored } from "@/lib/cover";
import { mayLeave, shortcutBlocked } from "@/lib/keys";
import { born } from "@/lib/people";
import { nextUrgent, say, VISITS, waitsFirst, whenFree } from "@/lib/urgent";
import { ANSWER, CALLS, TASKS } from "@/components/Calls";
import { SaveNotice } from "@/components/SaveNotice";

// Small line icons (24 px grid, stroke only), hand-drawn so there is no icon dependency.
const ICON: Record<string, string> = {
  "/worklist": "M4 6h16M4 12h16M4 18h10",
  "/schedule": "M5 5h14v15H5zM5 10h14M9 3v4M15 3v4",
  "/patients": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 4-6 8-6s8 2 8 6",
  "/tasks": "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
  "/claims": "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  "/balances": "M3 7h18v12H3zM3 11h18M7 15h4",
  "/reports": "M4 20V10M10 20V4M16 20v-7M22 20H2",
  "/staff": "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5M16 4.5a3.5 3.5 0 0 1 0 6M19 14.8c2 .8 3 2.6 3 5.2",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
};
export const Icon = ({ d, size = 20 }: { d: string; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICON[d] ?? d} /></svg>
);

// Mac keyboards say ⌘ where others say Ctrl (the shortcuts accept both everywhere).
export function useMod() {
  const [m, setM] = useState("Ctrl ");
  useEffect(() => { if (/Mac|iPhone|iPad/.test(navigator.platform)) setM("⌘"); }, []);
  return m;
}
export const ROLE_NAME: Record<Role, string> = { provider: "Provider", technician: "Technician", frontdesk: "Front desk", biller: "Biller", admin: "Admin" };
// "Dr. Demo Provider" -> "DP": first letters of the first two words after a title.
const initials = (n: string) => n.replace(/^(Dr|Mr|Ms|Mrs)\.?\s+/i, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const ready = (e: any) => !["signed", "billed"].includes(e.status) && !e.left_unseen && !!e.intake_done_at;
const waiting = (e: any) => !["signed", "billed"].includes(e.status) && !e.left_unseen && !e.intake_done_at;

// crumb: the grey line above the white sheet (defaults to the page title or the menu name); right: small status at its end.
export function Shell({ title, children, wide, crumb, right }: { title?: string; children: React.ReactNode; wide?: boolean; crumb?: React.ReactNode; right?: React.ReactNode }) {
  const [me, setMe] = useState<Role | null>(null);
  const MOD = useMod();
  const [name, setName] = useState("");
  const [uid, setUid] = useState<string | null>(null);
  const [here, setHere] = useState("");
  const [count, setCount] = useState<Record<string, number>>({});
  const [find, setFind] = useState(false);
  const [calls, setCalls] = useState<any[]>([]);   // patients on the phone: what no doctor has answered yet, and for the desk whom to call now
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
      const r = await api<{ user_id: string; role: Role; full_name?: string | null }>("/auth/me");
      setName(r.full_name ?? ""); setUid(r.user_id);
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
  useEffect(coverRestored, []);
  useEffect(() => {
    let t: ReturnType<typeof setInterval> | undefined, back: (() => void) | undefined, phone: (() => void) | undefined;
    setHere(location.pathname.replace(BASE, "").replace(/\/$/, ""));
    (async () => {
      const r = await verify();
      if (!r) return setState("down");
      setMe(r);
      setState("ok");
      // Counts on the sidebar: what is waiting for THIS role. Refreshed every 20 s, as background requests (a screen
      // left open does not keep the session alive).
      const has = (h: string) => NAV[r].some(([x]) => x === h);
      const day = new Date().toLocaleDateString("en-CA");   // YYYY-MM-DD, local
      // Latest request wins, per list (PR 83 review round 4): the timer and focus refreshes can overlap, and an older
      // answer arriving last would put back a stale day (a signed patient as "Up next", J / K over old statuses). A failed
      // request keeps what is shown (it used to empty the day list and zero the counts).
      const seen: Record<string, number> = {}, sent: Record<string, number> = {};
      const one = (k: string, on: boolean, path: string, use: (x: any) => void) => {
        if (!on) return;
        const n = sent[k] = (sent[k] ?? 0) + 1;
        api<any>(path, { background: true }).then((x) => { if (n === sent[k] && n > (seen[k] ?? 0)) { seen[k] = n; use(x); } }).catch(() => {});
      };
      // the doctor: calls nobody has answered. The desk: the doctor has said "come today", or answered an urgent call, and the patient does not know it yet
      const desk = r === "frontdesk" || r === "admin", now = (t: any) => t.title.endsWith("come today");
      const tell = (x: any[]) => whenFree(() => { dispatchEvent(new CustomEvent(TASKS, { detail: x }));   // the Tasks page shows the same rows
        if (desk) setCalls(x.filter((t) => t.kind === "call" && t.urgent && !(t.due_on > day)).sort((a, b) => +now(b) - +now(a)).map((t) => ({ ...t, first: true, mine: true, say: t.title.replace(/^Call the patient: /, "") }))); });
      const ring = () => one("calls", r === "provider" && !DEMO, "/calls?brief=true", (x) => whenFree(() => { setCount((c) => ({ ...c, calls: x.length })); setCalls(x.map((c: any) => ({ ...c, say: c.state === "told" ? `not told yet: ${ANSWER[c.answer]}` : `${c.answer === "again" ? "asked again: " : ""}${c.words.join(", ") || "eye problem"}` }))); }));
      phone = () => { ring(); one("tasks", true, "/tasks", tell); }; addEventListener(CALLS, phone);
      const load = () => {
        one("enc", has("/worklist"), "/encounters", (x) => { setEncs(x); dispatchEvent(new CustomEvent(VISITS, { detail: x })); setCount((c) => ({ ...c, "/worklist": x.filter(r === "technician" ? waiting : ready).length })); });
        one("tasks", true, "/tasks", (x) => { setCount((c) => ({ ...c, "/tasks": x.length })); tell(x); });
        ring();
        // the front desk's follow-ups to book are on its Tasks page too (components/FollowUps.tsx)
        one("recalls", r === "frontdesk" || r === "admin", "/recalls", (x) => setCount((c) => ({ ...c, recalls: x.length })));
        one("past", r === "frontdesk" || r === "admin", "/appointments?unresolved=true", (x) => setCount((c) => ({ ...c, past: x.length })));
        one("unread", r === "provider", "/imaging/unread", (x) => setCount((c) => ({ ...c, unread: x.length })));   // on Tasks too
        one("overlooked", r === "provider", "/tasks/overlooked", (x) => setCount((c) => ({ ...c, overlooked: byPatient(x).length })));   // on Tasks too, one row per patient
        one("claims", has("/claims"), "/claims/count", (x) => setCount((c) => ({ ...c, "/claims": x.attention })));
        one("appts", has("/schedule"), `/appointments?day=${day}`, (x) => setCount((c) => ({ ...c, "/schedule": x.filter((a: any) => a.status === "scheduled").length })));
      };
      load();
      t = setInterval(load, 20000);
      back = () => { if (document.visibilityState === "visible") load(); };   // back on this tab: refresh at once
      addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    })();
    // Shortcuts follow lib/keys.ts: nothing fires while typing (except Ctrl/Cmd K), while any dialog is open (the sign
    // confirmation included), or while a signature is being sent; J / K ask first when the page has unsaved edits.
    const key = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        if (shortcutBlocked(e, { allowTyping: true, allowModifiers: true })) { if (!e.defaultPrevented) e.preventDefault(); return; }
        e.preventDefault(); setFind(true);
      } else if (e.key === "/" && !shortcutBlocked(e)) { e.preventDefault(); setFind(true); }
      else if ((e.key === "j" || e.key === "k") && !shortcutBlocked(e)) { e.preventDefault(); jump.current(e.key === "j" ? 1 : -1); }
    };
    addEventListener("keydown", key);
    return () => { if (t) clearInterval(t); if (back) { removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); } if (phone) removeEventListener(CALLS, phone); removeEventListener("keydown", key); };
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
    if (k >= 0 && k < today.length && mayLeave()) go(pathOf(today[k]));
  };
  const time = (s: string) => clock(s);
  const n = (h: string) => (count[h] ?? 0) + (h === "/tasks" ? (count.recalls ?? 0) + (count.past ?? 0) + (count.unread ?? 0) + (count.overlooked ?? 0) + (count.calls ?? 0) : 0);
  const dotOf = (e: any) => (["signed", "billed"].includes(e.status) ? "done" : e.intake_done_at ? "ready" : "intake");
  // the red "now" line goes before the first visit checked in after this moment
  const nowAt = today.findIndex((e) => new Date(e.created_at).getTime() > Date.now());
  // the patient waiting for THIS role (provider: intake done; technician: intake not done), longest-checked-in first
  // (a physician's own urgent patient goes first, also while the technician still has them, and for the technician one who came with urgent words; not the one already open)
  const urgent = me === "provider" || tech ? nextUrgent(today.filter((e) => e.encounter_id !== openId && (!tech || waiting(e))), uid, tech) : undefined;
  const ringing = here === "/tasks" ? undefined : calls.find((c) => c.first);   // the server's order: whoever is on the phone, then patients who have come in or are booked for today
  const more = calls.filter((c) => c.first).length - 1;
  const next = urgent ?? (me === "provider" || me === "technician" ? today.find(tech ? waiting : (e) => ready(e) && !(waitsFirst(e) && e.encounter_id !== openId)) : undefined);
  const red = (href: string) => (href === "/worklist" ? !!urgent : href === "/tasks" && calls.some((c) => c.first));
  const mins = (e: any) => { const t = tech ? e.created_at : e.intake_done_at ?? (e === urgent ? e.created_at : null); return t ? Math.max(0, Math.round((Date.now() - new Date(t).getTime()) / 60000)) : null; };
  const seen = today.filter((e) => ["signed", "billed"].includes(e.status)).length;
  const stateOf = (e: any) => (["signed", "billed"].includes(e.status) ? "signed" : e.intake_done_at ? "ready for doctor" : "in intake");

  return (
    <div className="app">
      <nav className="side" aria-label="Main">
        <b className="brand"><span className="logo" aria-hidden="true" />Aetheris Eye Clinic</b>
        <button className="find" onClick={() => setFind(true)}><Icon d="search" size={14} /> <span className="lg">Search or jump to…</span><span className="nw">Search</span> <kbd>{MOD}K</kbd></button>
        {me && NAV[me].map(([href, label]) => (
          <a key={href} href={link(href)} className={here === href ? "on" : ""} aria-current={here === href ? "page" : undefined}>
            <Icon d={href} size={16} /> <span>{label}</span>{n(href) || (urgent && href === "/worklist") ? <em className={red(href) ? "urg" : ""} aria-label={`${n(href)} waiting${red(href) ? ", urgent" : ""}`}>{n(href) || "!"}</em> : null}
          </a>
        ))}
        <div role="status">{ringing && <a className="upnext urg" href={link("/tasks")} data-testid="side-call">
            <small>{me === "provider" ? "Patient called" : "Call the patient"}{ringing.taken_at && ` · ${span(minsSince(ringing.taken_at))} ago`}</small>
            <b>{ringing.last_name}, {ringing.first_name}</b><span>{ringing.say}{more > 0 && <><br />and {more} more</>}</span><i aria-hidden="true">Open →</i></a>}</div>
        {next && next.encounter_id !== openId && here !== "/worklist" && (
          <a className={"upnext" + (next === urgent ? " urg" : "")} href={link(pathOf(next))} data-testid="side-next">
            <small>{next === urgent ? "Urgent" : tech ? "Next for intake" : "Up next"}{mins(next) != null && ` · waiting ${mins(next)} min`}</small>
            <b>{next.last_name}, {next.first_name}</b><span>{next === urgent ? say(next.urgent) : next.chief_complaint || "visit"}</span><i aria-hidden="true">Open →</i>
          </a>)}
        {today.length > 0 && (
          <div className="day" aria-label="Today's patients">
            <div className="dayh"><b>{new Date().toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</b>
              <span>{seen} of {today.length} signed</span></div>
            <div className="dayprog" role="img" aria-label={`${seen} of ${today.length} visits signed`}><i style={{ width: `${(100 * seen) / today.length}%` }} /></div>
            {today.map((e, n) => (
              <div key={e.encounter_id}>
                {n === nowAt && <div className="nowline" aria-hidden="true">{time(new Date().toISOString())}</div>}
                <a href={link(pathOf(e))} className={"slot " + (e.encounter_id === openId ? "cur" : dotOf(e) === "done" ? "done" : "")}
                  aria-current={e.encounter_id === openId ? "page" : undefined}>
                  <span className="tm">{time(e.created_at)}</span>
                  <span><b>{e.last_name}, {e.first_name}</b>{e.urgent ? <small className={waitsFirst(e) ? "urgt" : ""}>{say(e.urgent)}</small> : <small className={e.worry?.length ? "warn" : ""}>{e.worry?.[0] ?? (e.chief_complaint || stateOf(e))}</small>}</span>
                  <i className={"sdot " + dotOf(e)} title={stateOf(e)} aria-label={stateOf(e)} />
                </a>
              </div>
            ))}
          </div>
        )}
        <span className="grow" />
        <p className="keys" aria-label="Keyboard shortcuts"><kbd>{MOD}K</kbd> search{today.length > 0 && <> · <kbd>J</kbd> <kbd>K</kbd> next / previous patient</>}</p>
        <div className="who">
          {me && <span className="me" title={ROLE_NAME[me]}><span className="av" aria-hidden="true">{initials(name) || me.slice(0, 2)}</span>
            <span>{name || ROLE_NAME[me]}</span>{name && <span className="sr"> · {ROLE_NAME[me]}</span>}</span>}
          <span className="whoacts">
            {DEMO && <DemoReset />}
            {!DEMO && <a href={link("/sessions")} className={here === "/sessions" ? "on" : ""}>Sessions</a>}
            <button className="link" onClick={() => signOut()}>Sign out</button>
          </span>
        </div>
      </nav>
      <div className="pane">
        {/* narrow screens have no sidebar card: the urgent patient stands above the page there */}
        {urgent && here !== "/worklist" && <a className="urgbar" href={link(pathOf(urgent))} data-testid="urgent-bar"><b>Urgent: {urgent.last_name}, {urgent.first_name}</b> {say(urgent.urgent)}</a>}
        {ringing && <a className="urgbar" href={link("/tasks")} data-testid="call-bar"><b>{me === "provider" ? "Patient called" : "Call the patient"}: {ringing.last_name}, {ringing.first_name}</b> {ringing.say}{more > 0 && ` · and ${more} more`}</a>}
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
      <SaveNotice />
      {find && me && <Find me={me} close={() => setFind(false)} />}
    </div>
  );
}

// The Ctrl K box. Any part of a name, a phone number or a birthday (3/14/1950) finds patients; today's
// visits and the role's pages match by name. Arrow keys + Enter, Esc closes.
function Find({ me, close }: { me: Role; close: () => void }) {
  const [q, setQ] = useState("");
  const [encs, setEncs] = useState<any[]>([]);
  const [pts, setPts] = useState<{ q: string; rows: any[]; failed?: boolean }>({ q: "", rows: [] });   // which words these patients answer
  const [enter, setEnter] = useState(false);   // Enter was pressed before the answer came: it opens what is found, never what stood there for earlier words
  const newest = useRef(0);
  const [i, setI] = useState(0);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => { box.current?.focus(); api<any[]>("/encounters").then(setEncs).catch(() => {}); }, []);
  useEffect(() => {
    const n = ++newest.current, got = (rows: any[], failed = false) => { if (n === newest.current) setPts({ q, rows, failed }); };
    if (!q.trim()) return got([]);
    const t = setTimeout(() => api<any[]>("/patients/search", { body: { q } }).then((r) => got(r)).catch(() => { got([], true); setEnter(false); }), 150);
    return () => clearTimeout(t);
  }, [q]);
  const s = q.trim().toLowerCase(), words = s.split(/[\s,]+/).filter(Boolean);
  const visitPath = (e: any) => (me === "technician" && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id;
  const items: { group: string; label: string; sub?: string; path: string }[] = [
    ...encs.filter((e) => !["signed", "billed"].includes(e.status) && words.every((w) => `${e.last_name} ${e.first_name}`.toLowerCase().includes(w)))
      .slice(0, 6).map((e) => ({ group: "Today's visits", label: `${e.last_name}, ${e.first_name}`, sub: e.chief_complaint ?? "", path: visitPath(e) })),
    ...pts.rows.slice(0, 8).map((p) => ({ group: "Patients", label: `${p.last_name}, ${p.first_name}`, sub: `born ${born(p.dob)}${p.phone ? ` · ${p.phone}` : ""}${p.former_names?.length ? ` · formerly ${p.former_names.join(", ")}` : ""}`, path: `/patient?id=${p.patient_id}` })),
    ...NAV[me].filter(([, l]) => !s || l.toLowerCase().includes(s)).map(([h, l]) => ({ group: "Go to", label: l, path: h })),
  ];
  const pick = (n: number) => { if (items[n] && mayLeave()) go(items[n].path); };
  useEffect(() => { if (enter && pts.q === q) { setEnter(false); if (pts.rows.length < 2 && !pts.rows[0]?.loose) pick(0); } }, [enter, pts]);   // several people, or one who is not quite what was typed: nobody has seen yet who stands there
  return (
    <div className="scrim" onClick={close}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Search" onClick={(e) => e.stopPropagation()}>
        <div className="row"><Icon d="search" />
          <input ref={box} value={q} placeholder="Patient name, phone, birthday or page" aria-label="Search"
            onChange={(e) => { setQ(e.target.value); setI(0); setEnter(false); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") { e.preventDefault(); close(); }
              if (e.key === "Tab") e.preventDefault();   // one field: focus stays in the search box
              if (e.key === "ArrowDown") { e.preventDefault(); setI((i + 1) % Math.max(items.length, 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((i - 1 + items.length) % Math.max(items.length, 1)); }
              if (e.key === "Enter") { if (s && pts.q !== q) setEnter(true); else pick(i); }
            }} /><kbd>esc</kbd>
        </div>
        <div className="results" role="listbox">
          {pts.failed && pts.q === q && <p className="bad" role="alert">The search for patients did not answer. Type again to retry.</p>}
          {items.length === 0 && !(pts.failed && pts.q === q) && <p className="muted">{!s ? "Type to search." : pts.q !== q ? "Searching…" : "No match. Patients are found by any part of the name, phone number or birthday."}</p>}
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
        <p className="muted hint"><span>↑↓ move</span><span>↵ open</span><span>esc close</span><span style={{ marginLeft: "auto" }}>birthday: 1/22/1960</span></p>
      </div>
    </div>
  );
}

// The demo keeps everything in this browser (lib/demo.ts). Reset deletes it after a plain confirmation; a fresh clinic
// day is then made for today. Shown in the sidebar and under the worklist (the sidebar is a tab bar on small screens).
export function DemoReset({ className = "link demo-reset" }: { className?: string }) {
  if (!DEMO) return null;
  return <button className={className} onClick={() => {
    if (!confirm("Reset the demo?\n\nThis deletes every patient, visit, note and claim created in this browser and starts a fresh clinic day. It cannot be undone.")) return;
    try { localStorage.removeItem(KEY); } catch { /* nothing stored */ }
    location.reload();
  }}>Reset demo…</button>;
}

export function Msg({ m }: { m: { text: string; cls: string } | null }) {
  return m ? <p className={"msg " + m.cls} role={m.cls === "bad" ? "alert" : "status"}>{m.text}</p> : null;
}

// said: the text beside it, which often names the eye already ("Refer to cornea OD")
export const EYE = (e?: string | null, said = "") => (e && e !== "NA" && !new RegExp(`\\b${e}\\b`).test(said) ? <span className="eye">{e}</span> : null);
export const day = (s?: string | null) => (s ? String(s).slice(0, 10) : "");
