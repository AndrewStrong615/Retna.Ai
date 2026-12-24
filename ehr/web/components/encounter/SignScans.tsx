"use client";
// Today's unread scans inside the signing window: each picture with the words the physician already said about it, and ONE press, "These are my
// reads", for all of them. Nothing is a read before that press, and it takes only words that stand here in full beside a picture that is really on
// the screen. Words from the exam, or whose eye is not sure, are chosen with a press of their own: a flat macula at the slit lamp is not what the
// scan showed. What was chosen that way is also saved by Sign, which then says so. A scan without words is one line, and so is one of both eyes whose
// words are not certain: one sentence would close it for the other eye too.
// The list is the one the window opened with: a scan that is read keeps its place, and one whose words or pictures change meanwhile is not
// taken any more, so nothing moves or changes under a finger. What it shows and saves is the page's own list (components/ScanReads.tsx useReads).
import { useEffect, useState } from "react";
import { link } from "@/lib/api";
import { chosenReads, readHere, SCANS_CHANGED, useReads, type ReadsProps } from "@/components/ScanReads";
import { EyeTag, ImageTile, KINDS, studyDate } from "@/components/Imaging";

export function SignScans(props: ReadsProps) {
  const { stale, studies } = props, { rows, Lost, msg, busy, save, urls, get, saw } = useReads(props, true);
  const [atFirst] = useState(() => rows.map((r) => ({ r, options: r.text.trim() || r.eye === "OU" ? [] : r.chips.filter((c) => c.from !== "You typed"), prior: r.pairs.length === 1 ? r.pairs[0].prior : null,
    from: (r.k.text === undefined || r.gone ? r.o.from : r.k.from) || "You typed this" })));
  const [early] = useState(!!stale);     // no words then: the window did not wait any longer, or the dictation was changed
  const [out, setOut] = useState<string[]>([]), [choice, setChoice] = useState<Record<string, string>>({});
  const list = atFirst.map(({ r: was, options, prior, from }) => {
    const live = rows.find((x) => x.key === was.key), r = live ?? was, words = options.length ? choice[r.key] ?? "" : was.text, now = studies.find((s: any) => s.study_id === r.key);
    const changed = !!live && (live.moved || (options.length ? !!words && !live.chips.some((c) => c.text === words) : live.text !== was.text));
    return { ...r, options, prior, from, words, changed, gone: !live, read: !live && (readHere(r.key) || now?.read_status === "current" && now.interpretation === words.trim()),
      can: !!live && !changed && !r.viewer && !!words.trim(), left: out.includes(r.key), none: !options.length && !words.trim() };
  });
  const mine = list.filter((r) => r.can && !r.left), ready = mine.filter((r) => r.shown), open = list.filter((r) => !r.gone).length, wait = ready.length < mine.length, off = busy || !mine.length || wait;
  const chosen = list.filter((r) => r.options.length && r.words && !r.gone);
  const take = (these: typeof list, still?: () => boolean) => save(these.map((r) => ({ ...r, text: r.words })), still);
  useEffect(() => {
    const was = chosenReads.n; chosenReads.n = chosen.length;
    chosenReads.save = async (still) => {
      if (busy) return "Not signed yet: the last save is still finishing. Press Sign again.";
      const not = chosen.find((r) => !r.can || !r.shown);
      if (not) return `Not signed: the words you chose for ${not.name} cannot be saved, because ${not.can ? not.broken ? "its picture could not be loaded" : "its picture is still loading" : "its pictures or words changed"}. Press them again to leave them out.`;
      await take(chosen, still); return chosen.every((r) => readHere(r.key)) ? "" : "Not signed: a scan could not be saved. It says why above.";
    };
    if (was !== chosenReads.n) window.dispatchEvent(new Event(SCANS_CHANGED));
  });
  useEffect(() => () => { chosenReads.n = 0; }, []);
  if (!atFirst.length) return null;
  return (
    <div className="signscans" data-testid="sign-scans">
      {list.map((r) => {
        const before = r.prior?.all.filter((s: any) => s.read_status === "current" && s.interpretation).map((s: any) => s.interpretation).join(" ");
        const head = <header><EyeTag eye={r.eye} /> <b>{KINDS[r.kind] ?? r.kind}</b> <a className="btn" href={link(`/imaging?id=${r.key}`)} target="_blank" rel="noreferrer" aria-label={`Open large: ${r.name}`}>Open large</a></header>;
        const row = { "data-testid": "sign-scan", "data-study": r.key, "aria-label": r.name };
        if (r.none) return <article key={r.key} className="signscan none" {...row} data-need="words">{head}<p className="muted sm">{early ? "The words for this scan could not be used when this window opened: read it on the page." : r.eye === "OU" ? "This scan shows both eyes: open it, or read it on the page." : "Nothing was said about this scan."} It stays unread.</p></article>;
        return (
          <article key={r.key} className={"signscan" + (r.left ? " left" : "")} {...row} data-need={r.gone ? "read" : r.options.length && !r.words ? "choice" : r.can ? "press" : "words"}>
            <div className="pics">{r.imgs.map((i: any) => <div key={i.instance_id}>{i.laterality !== r.eye && <EyeTag eye={i.laterality} />}<ImageTile i={i} urls={urls} get={get} lean onShown={(ok) => saw(i.instance_id, ok)} /></div>)}</div>
            <div className="what">
              {head}
              {before && <p className="muted sm">Last time, {studyDate(r.prior!.s)}: {before}</p>}
              {r.o.note && r.options.length > 0 && <p className="warn sm">{r.o.note}</p>}
              {r.options.length > 0 ? <div role="group" aria-label={`Your read: ${r.name}`}>{r.options.map((c) => <button key={c.from + c.text} className="offer" aria-pressed={r.words === c.text} disabled={r.gone} aria-disabled={busy || r.gone}
                  onClick={(e) => { if (e.detail < 2 && !busy) setChoice(({ [r.key]: had, ...x }) => (had === c.text ? x : { ...x, [r.key]: c.text })); }}><span className="from">{c.from}</span> {c.text}</button>)}</div>
                : <p data-testid="sign-scan-words"><span className="from">{r.from}</span> “{r.words}”</p>}
              {r.read ? <p className="ok sm" role="status">✓ Read</p> : r.gone ? <p className="warn sm">Not saved from here: this scan was read or changed elsewhere.</p>
                : r.viewer ? <p className="warn sm">Not every file of this scan can be shown here: open it to read it.</p>
                : r.changed ? <p className="warn sm" role="alert">The pictures or the words of this scan changed. Go back to the page and look again.</p>
                : r.can && !r.options.length && <button className="link" disabled={busy} aria-pressed={r.left} aria-label={`Not this one: ${r.name}`} onClick={(e) => { if (e.detail < 2) setOut((x) => (r.left ? x.filter((k) => k !== r.key) : [...x, r.key])); }}>{r.left ? "Left out. Take it in again" : "Not this one"}</button>}
              {r.k.refused && !r.gone && <p className="bad sm" role="alert">{r.k.refused}</p>}
            </div>
          </article>); })}
      {list.some((r) => !r.none) && <div className="allreads">
        {/* aria-disabled and not disabled: the button keeps the focus, so Escape and Tab go on working in the window */}
        <button aria-disabled={off} data-testid="save-reads-here" onClick={(e) => { if (e.detail < 2 && !off) void take(ready); }}>
          {busy ? "Saving…" : !open ? "All read" : mine.length && mine.length < open ? `These are my reads (${mine.length} of ${open})` : "These are my reads"}</button>
        <span className="muted sm" role="status">{msg && <b className="ok">{msg} </b>}{wait ? mine.some((r) => r.broken) ? "A picture could not be loaded: leave that scan out, or open it. " : "Pictures are still loading. " : ""}{open > 0 && "What is not read stays on your Tasks."}</span>
      </div>}
      {Lost}
    </div>);
}
