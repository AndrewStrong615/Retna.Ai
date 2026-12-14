"use client";
// The signed-in user's own sessions (devices), from the server: end one, or sign out everywhere.
// Everything here is enforced by the server (POST /auth/sessions/{id}/revoke, /auth/logout-all); a revoked session
// cannot make another request or refresh, whatever the other device still holds.
import { useEffect, useState } from "react";
import { api, errText, signOut } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";

const when = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

export default function Sessions() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  // The list is the server's, re-read after every change and whenever the tab comes back into view (another device
  // may have ended a session meanwhile). If it cannot be read, the old list is hidden rather than shown as current.
  const load = () => api<any[]>("/auth/sessions").then(setRows).catch((x) => {
    setRows(null);
    setMsg({ text: `Could not load your sessions: ${errText(x)}`, cls: "bad" });
  });
  useEffect(() => {
    void load();
    const again = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", again);
    return () => document.removeEventListener("visibilitychange", again);
  }, []);
  const end = async (s: any) => {
    if (s.current) return signOut();
    try { await api(`/auth/sessions/${s.session_id}/revoke`, { method: "POST" }); setMsg({ text: "Session ended.", cls: "ok" }); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); load(); }   // e.g. already ended elsewhere: show the real list
  };
  return (
    <Shell title="Sessions">
      <Msg m={msg} />
      <div className="card">
        <p className="muted">Where you are signed in. A session ends after a period without activity, or at the end time shown, whichever comes first.</p>
        {rows === null && !msg && <p className="muted">Loading…</p>}
        {rows?.length === 0 && <p className="muted">No open sessions.</p>}
        {rows?.map((s) => (
          <div key={s.session_id} className="row item">
            <span style={{ flex: 1 }}>{s.user_agent || "Unknown browser"} {s.current && <span className="chip">this device</span>}
              <div className="muted">Signed in {when(s.created_at)} · last active {when(s.last_activity_at)} · ends by {when(s.absolute_expires_at)}</div></span>
            <button onClick={() => end(s)}>{s.current ? "Sign out" : "End session"}</button>
          </div>))}
      </div>
      <button onClick={() => { setMsg(null); void load(); }}>Refresh list</button>{" "}
      <button className="big" onClick={() => confirm("Sign out of every device, including this one?") && signOut(true)}>Sign out everywhere</button>
    </Shell>
  );
}
