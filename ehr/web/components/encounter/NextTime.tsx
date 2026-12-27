"use client";
// Notes for the next visit (backend/app/next_time.py): "do gonioscopy", kept word for word until somebody presses Done. On top of the next visit for the physician and the technician,
// with day and name; also with the assistant turned off, because a promise stands. Nothing here reads the words, and they are never on a page for the patient or read aloud.
import { useEffect, useRef, useState } from "react";
import { errText } from "@/lib/api";
import { pressNext, type NextTime as Row } from "@/lib/encounter/adapter";
import { daysBetween, span } from "@/lib/encounter/treatments";
import { dateWords } from "@/lib/time";

const day = (s: string) => dateWords(String(s).slice(0, 10));
const HEAD = { now: "Noted for this visit", kept: "For the next visit", later: "Again next time", done: "Done" };

/** `visit`: the visit whose page this is, null on the chart (today = the clinic's day). `off`: signed, cancelled or somebody else's page: to read only. */
export function NextTime({ rows, visit, today, provider, change, reload, off }: { rows: Row[] | undefined; visit: string | null; today: string; provider: boolean; change: (rows: Row[]) => void; /** somebody else has pressed first: what stands there now */ reload: () => unknown; off?: boolean }) {
  const [busy, setBusy] = useState(""), [err, setErr] = useState(""), lock = useRef(false), box = useRef<HTMLElement>(null), pressed = useRef(false), ended = useRef(new Set<string>());      // ended: on the chart, what was pressed here can be undone until the page is left
  const press = (r: Row, act: Parameters<typeof pressNext>[1]) => async (e: React.MouseEvent) => {
    if (e.detail > 1 || lock.current) return;      // the second click of a double click must not undo the first, or press the next line
    lock.current = true; setBusy(r.next_id); setErr("");
    try { const d = await pressNext(r.next_id, act, visit); if (act === "done") ended.current.add(r.next_id); pressed.current = true; change(d.next_time); } catch (x: any) { if (x?.status && x.status < 500) void reload(); setErr(`“${r.words}” was not changed: ${errText(x)}`); } finally { lock.current = false; setBusy(""); }
  };
  // the button that was pressed is gone with its press: the cursor stays here, so that the next letter is no shortcut (K = another patient)
  useEffect(() => { if (pressed.current) { pressed.current = false; if (document.activeElement === document.body) box.current?.focus(); } }, [rows]);
  const all = (rows ?? []).map((r) => ({ ...r, place: r.place ?? (!r.ended_on ? "now" as const : ended.current.has(r.next_id) ? "done" as const : undefined) }));
  const groups = (["now", "kept", "later", "done"] as const).map((g) => ({ g, list: all.filter((r) => r.place === g) })).filter((x) => x.list.length);
  if (!groups.length) return null;
  const button = (r: Row, act: Parameters<typeof pressNext>[1], label: string) => <button className="mini" onClick={press(r, act)} disabled={!!busy} aria-label={`${label}: ${r.words}`} data-testid={`next-${act.replace(" ", "-")}`}>{label}</button>;
  return (
    <section className="nexttime" ref={box} tabIndex={-1} aria-label="Notes for the next visit" data-testid="next-time">
      {groups.map(({ g, list }) => <div key={g} className={g} data-testid={`next-${g}`}><h3>{visit || g === "done" ? HEAD[g] : HEAD.kept}</h3><ul>
        {list.map((r) => { const ago = daysBetween(String(r.said_on).slice(0, 10), today); return <li key={r.next_id}>
          <span className="say"><b>{r.words}</b> <span className="src">{g === "done" ? [r.ended_by_name, r.ended_on && day(r.ended_on)].filter(Boolean).join(" · ") : g === "kept" ? (provider ? "" : r.by) : `${r.by} · ${day(r.said_on)}${ago > 0 ? `, ${span(ago)} ago` : ""}`}{g !== "done" && r.again_on && g !== "later" && ` · put off ${day(r.again_on)}`}</span></span>
          {!off && <span className="acts">
            {g === "now" && <>{button(r, "done", "Done")}{visit && button(r, "again", "Again next time")}</>}
            {g === "kept" && provider && button(r, "take back", "Take back")}
            {(g === "later" || g === "done") && button(r, "open", "Undo")}</span>}</li>; })}</ul></div>)}
      {err && <p className="bad" role="alert">{err}</p>}
    </section>);
}
