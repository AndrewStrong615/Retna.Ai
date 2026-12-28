"use client";
// What the patient really takes, beside the words it was said in (lib/encounter/useTakes.ts). Every row says what stands on the list, in whose words it is different, and each button what it files.
import { noRepeat } from "@/lib/keys";
import type { Takes as T } from "@/lib/encounter/useTakes";
import type { Helper } from "./Assistant";

export function Takes({ t, told, off }: { t: T; /** what was typed to the assistant: such a row can be taken back */ told: Helper["told"]; off: boolean }) {
  if (!t.lines.length) return null;
  // a button that goes away with its press hands the cursor on to what stands there now: else the next letter typed is a shortcut
  const once = (go: () => unknown) => (e: React.MouseEvent) => { if (e.detail > 1) return; const li = e.currentTarget.closest("li"), all = li?.parentElement, i = li ? [...all!.children].indexOf(li) : 0;
    void Promise.resolve(go()).then(() => setTimeout(() => { if (all?.isConnected && document.activeElement === document.body) (all.children[Math.min(i, all.children.length - 1)] as HTMLElement | undefined)?.querySelector("button")?.focus({ preventScroll: true }); }, 60)); };
  return <section className="asst facts takes" aria-label="What the patient takes, compared with the medication list" data-testid="takes"><h3>What the patient takes, compared with the list</h3>
    <ul aria-live="polite" onKeyDown={noRepeat}>{t.lines.map(({ row: r, did }, i) => {
      const { busy, err } = t.state[r.id] ?? {}, no = off || !!busy, mine = did ? undefined : told.meds.find((x) => x.say.includes(r.said) && told.canTake(x)), press = (what: Parameters<T["press"]>[1], label: string, eye?: string) =>
        <button key={label} className="mini" onClick={once(() => t.press(r, what, eye))} disabled={no} data-testid={`takes-${what.replace(" ", "-")}`} aria-label={`${label}: ${r.label}`}>{label}</button>;
      if (did) return <li key={r.id} data-testid="takes-done"><span className="say"><b>{did.text}</b>{did.gone && <span className="warn" data-testid="takes-gone"> The words it came from are not in your text any more. Undo it if it is not so.</span>}{did.err && <span className="err" role="alert"> {did.err}</span>}</span>
        <span className="acts">{did.undo && <button className="mini" onClick={once(() => t.undo(r.id))} disabled={off || did.busy} data-testid="takes-undo">Undo</button>}<button className="mini" onClick={once(() => t.drop(r.id, true))} disabled={did.busy}>Close</button></span></li>;
      return <li key={r.id} data-testid="takes-row" data-kind={r.kind}>
        <span className="say">{r.label && <><b>{r.label}</b>: </>}{r.why && `${r.label ? r.why[0].toLowerCase() + r.why.slice(1) : r.why} `}{(t.lines[i - 1]?.did || t.lines[i - 1]?.row.said !== r.said) && <span className="src">{r.by === "plan" ? "Your plan" : "Said"}: “{r.said}”</span>}
          {r.warn?.map((x) => <span key={x} className="warn" role="note"> {x}</span>)}{err && <span className="err" role="alert"> {err}</span>}</span>
        <span className="acts">{r.kind === "add" && (r.ask_eye ? <>Put on the list for {([["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both eyes"], ["NA", "No eye"]] as const).map(([e, x]) => press("add", x, e))}</> : press("add", "Put on the list"))}
          {r.kind === "off" && <>{press("not using", "Keep it, not used now")}{r.take_off && press("off", "Take off the list")}</>}
          {r.kind === "use" && press("differently", "Write it on the line")}{r.kind === "again" && press("again", "Used again")}
          {mine ? <button className="mini" onClick={once(() => told.takeBack(mine.id))} disabled={no} data-testid="takes-back">Take back</button> : <button className="mini" onClick={once(() => t.drop(r.id))} disabled={busy} data-testid="takes-no">Not needed</button>}</span></li>; })}</ul></section>;
}
