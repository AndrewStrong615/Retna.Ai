"use client";
// Today's unread scans inside the signing window: each picture with the words the physician already said about it, and ONE press, "These are my
// reads", for all of them. Nothing is a read before that press, and it takes only words that stand here in full beside a picture that is really on
// the screen. A scan with several possible wordings needs a press to choose one; one with none stays unread; leaving a scan out is one press (a chosen wording is pressed again).
// The list is the one the window opened with: a scan that is read keeps its place, and one whose words or pictures change meanwhile is not
// taken any more, so nothing moves or changes under a finger. What it shows and saves is the page's own list (components/ScanReads.tsx useReads).
import { useState } from "react";
import { link } from "@/lib/api";
import { readHere, useReads, type ReadsProps } from "@/components/ScanReads";
import { EyeTag, ImageTile, KINDS, studyDate } from "@/components/Imaging";

export function SignScans(props: ReadsProps) {
  const { stale, studies } = props, { rows, Lost, msg, busy, save, urls, get, saw } = useReads(props, true);
  const [atFirst] = useState(() => rows.map((r) => ({ r, options: r.text.trim() ? [] : r.chips.filter((c) => c.from !== "You typed"), prior: r.pairs.length === 1 ? r.pairs[0].prior : null,
    from: r.one?.from || (r.k.text === undefined || r.gone ? r.o.from : r.k.from) || "You typed this" })));
  const [out, setOut] = useState<string[]>([]), [choice, setChoice] = useState<Record<string, string>>({});
  if (!atFirst.length) return null;
  const list = atFirst.map(({ r: was, options, prior, from }) => {
    const live = rows.find((x) => x.key === was.key), r = live ?? was, words = options.length ? choice[r.key] ?? "" : was.text;
    const changed = !!live && (live.moved || (options.length ? !!words && !live.chips.some((c) => c.text === words) : live.text !== was.text));
    return { ...r, options, prior, from, words, changed, read: readHere(r.key) || !live && studies.find((s: any) => s.study_id === r.key)?.read_status === "current", gone: !live,
      can: !!live && !changed && !r.viewer && !!words.trim(), left: out.includes(r.key) };
  });
  const mine = list.filter((r) => r.can && !r.left), ready = mine.filter((r) => r.shown), open = list.filter((r) => !r.gone).length, wait = ready.length < mine.length;
  return (
    <div className="signscans" data-testid="sign-scans">
      {list.map((r) => {
        const before = r.prior?.all.filter((s: any) => s.read_status === "current" && s.interpretation).map((s: any) => s.interpretation).join(" "), name = KINDS[r.kind] ?? r.kind;
        return (
          <article key={r.key} className={"signscan" + (r.left ? " left" : "")} data-testid="sign-scan" data-study={r.key} data-need={r.gone ? "read" : r.options.length && !r.words ? "choice" : r.can ? "press" : "words"} aria-label={r.name}>
            <div className="pics">{r.imgs.map((i: any) => <ImageTile key={i.instance_id} i={i} urls={urls} get={get} lean onShown={(ok) => saw(i.instance_id, ok)} />)}</div>
            <div className="what">
              <header><EyeTag eye={r.eye} /> <b>{name}</b> <a href={link(`/imaging?id=${r.key}`)} target="_blank" rel="noreferrer" aria-label={`Open large: ${r.name}`}>Open large</a></header>
              {before && <p className="muted sm">Last time, {studyDate(r.prior!.s)}: {before}</p>}
              {r.o.note && r.options.length > 0 && <p className="warn sm">{r.o.note}</p>}
              {r.options.length > 0 ? <div role="group" aria-label={`Your read: ${r.name}`}>{r.options.map((c) => <button key={c.from + c.text} className="offer" aria-pressed={r.words === c.text} disabled={busy || r.gone}
                  onClick={(e) => { if (e.detail < 2) setChoice(({ [r.key]: had, ...x }) => (had === c.text ? x : { ...x, [r.key]: c.text })); }}><span className="from">{c.from}</span> {c.text}</button>)}</div>
                : r.words.trim() ? <p data-testid="sign-scan-words"><span className="from">{r.from}</span> “{r.words}”</p>
                : <p className="muted sm">{stale ? "The words for this scan are not ready." : "Nothing was said about this scan."} It stays unread.</p>}
              {r.read ? <p className="ok sm" role="status">✓ Read</p> : r.gone ? <p className="warn sm">This scan is no longer waiting to be read here.</p>
                : r.viewer ? <p className="warn sm">Not every file of this scan can be shown here: open it to read it.</p>
                : r.changed ? <p className="warn sm" role="alert">The pictures or the words of this scan changed. Go back to the page and look again.</p>
                : r.can && !r.options.length && <button className="link" disabled={busy} aria-pressed={r.left} aria-label={`Not this one: ${r.name}`} onClick={(e) => { if (e.detail < 2) setOut((x) => (r.left ? x.filter((k) => k !== r.key) : [...x, r.key])); }}>{r.left ? "Left out. Take it in again" : "Not this one"}</button>}
              {r.k.refused && !r.gone && <p className="bad sm" role="alert">{r.k.refused}</p>}
            </div>
          </article>); })}
      {Lost}
      <div className="allreads">
        <button disabled={busy || !mine.length || wait} data-testid="save-reads-here" onClick={(e) => { if (e.detail < 2) void save(ready.map((r) => ({ ...r, text: r.words }))); }}>
          {busy ? "Saving…" : !open ? "All read" : mine.length && mine.length < open ? `These are my reads (${mine.length} of ${open})` : "These are my reads"}</button>
        <span className="muted sm" role="status">{msg && <b className="ok">{msg} </b>}{wait ? mine.some((r) => r.broken) ? "A picture could not be loaded: leave that scan out, or open it. " : "Pictures are still loading. " : ""}{open > 0 && "What is not read stays on your Tasks."}</span>
      </div>
    </div>);
}
