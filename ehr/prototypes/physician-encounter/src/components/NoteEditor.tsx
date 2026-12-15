import { EXAM_ROWS } from "../fixtures";
import { draftUsable, patientOf, reviewOpen, transcriptParts } from "../selectors";
import { Icon } from "../ui/Icons";
import { EyeBadge, SourceTag } from "./common";
import { EvidencePanel } from "./EvidencePanel";
import { ReviewItemView } from "./ReviewItem";
import type { Action } from "../reducer";
import type { Draft, Eye, State } from "../types";

const SRC_WORD: Record<string, string> = { dictation: "dictated", technician: "technician", previous: "prior note", assistant: "AI draft", physician: "edited by you" };

/** Provenance without the noise: dictated is the default, so it is NOT tagged (screen readers still hear "source: dictated").
 *  Anything else (AI wording, prior note, your edit) gets a tag, and every entry has an info button for the evidence. */
function FieldMeta({ s, d, k }: { s: State; d: (a: Action) => void; k: string }) {
  const f = s.draft!.fields[k];
  if (f.value === null) return null;
  const hasSource = f.evidence.length > 0 || f.source !== "dictation";
  return (
    <div className="meta">
      <span className="sr-only">Source: {SRC_WORD[f.source]}.</span>
      {f.source !== "dictation" && <SourceTag source={f.source} />}
      {hasSource && <button className="infobtn" onClick={() => d({ type: "SELECT_FIELD", key: s.selected === k ? null : k })} aria-expanded={s.selected === k} aria-label={`Show source for ${k.replace(/_/g, " ")}`} title="Show source"><Icon n="info" size={14} /></button>}
    </div>
  );
}

/** Inline evidence, directly under the entry it explains. */
function InlineEvidence({ s, d, k }: { s: State; d: (a: Action) => void; k: string }) {
  if (s.selected !== k) return null;
  return <EvidencePanel s={s} onClose={() => d({ type: "SELECT_FIELD", key: null })} />;
}

function ExamTable({ s, d, ro }: { s: State; d: (a: Action) => void; ro: boolean }) {
  const dr = s.draft!;
  const last = patientOf(s).profile.lastVisit;
  const flaggedFields = new Set(reviewOpen(dr).map((r) => r.field));
  const cell = (key: string, eye: Eye, label: string) => {
    const f = dr.fields[key];
    const was = last.exam[key];
    const changed = f.value !== null && was !== undefined && was !== f.value;
    return (
      <td>
        <div className={"field" + (f.source === "physician" ? " edited" : "") + (flaggedFields.has(key) ? " flagged" : "") + (f.value === null ? " empty" : "")}>
          <input type="text" aria-label={`${eye} ${label}`} id={`field-${key}`} value={f.value ?? ""} placeholder="Not documented" disabled={ro}
            onChange={(e) => d({ type: "EDIT_FIELD", key, value: e.target.value })} />
          <FieldMeta s={s} d={d} k={key} />
          {changed && <div className="was">Changed. Last visit: {was}</div>}
        </div>
      </td>
    );
  };
  return (
    <table className="exam">
      <caption className="sr-only">Exam findings by eye</caption>
      <thead><tr><th scope="col">Exam findings</th><th scope="col"><EyeBadge eye="OD" /></th><th scope="col"><EyeBadge eye="OS" /></th></tr></thead>
      <tbody>
        {EXAM_ROWS.flatMap((r) => {
          const rows = [<tr key={r.key}><td className="row">{r.label}</td>{cell(`${r.key}_od`, "OD", r.label)}{cell(`${r.key}_os`, "OS", r.label)}</tr>];
          for (const eye of ["od", "os"]) if (s.selected === `${r.key}_${eye}`) rows.push(<tr key={`ev-${eye}`}><td colSpan={3} style={{ padding: "0 14px 8px" }}><InlineEvidence s={s} d={d} k={`${r.key}_${eye}`} /></td></tr>);
          for (const item of dr.review.filter((x) => x.field.startsWith(r.key + "_"))) rows.push(<tr key={item.id}><td colSpan={3} style={{ padding: "0 14px 8px" }}><ReviewItemView s={s} d={d} item={item} /></td></tr>);
          return rows;
        })}
      </tbody>
    </table>
  );
}

function TextField({ s, d, k, label, multiline, ro, rows = 2 }: { s: State; d: (a: Action) => void; k: string; label: string; multiline?: boolean; ro: boolean; rows?: number }) {
  const f = s.draft!.fields[k];
  const flagged = reviewOpen(s.draft).some((r) => r.field === k);
  const missingRequired = k === "assessment" && !f.value?.trim();
  return (
    <div className="textfield">
      <label className="l" htmlFor={`field-${k}`}>{label}{missingRequired && <span className="badge warn">Required</span>}</label>
      <div className={"field" + (f.source === "physician" ? " edited" : "") + (flagged ? " flagged" : "")}>
        {multiline
          ? <textarea id={`field-${k}`} rows={rows} value={f.value ?? ""} disabled={ro} onChange={(e) => d({ type: "EDIT_FIELD", key: k, value: e.target.value })} aria-describedby={missingRequired ? "assessment-req" : undefined} />
          : <input type="text" id={`field-${k}`} value={f.value ?? ""} disabled={ro} placeholder="Not documented" onChange={(e) => d({ type: "EDIT_FIELD", key: k, value: e.target.value })} />}
        <FieldMeta s={s} d={d} k={k} />
        {missingRequired && <div id="assessment-req" className="banner bad" style={{ margin: 0 }} role="alert">An assessment is required to sign. It cannot be dismissed, only written.</div>}
      </div>
      <InlineEvidence s={s} d={d} k={k} />
    </div>
  );
}

function TranscriptTab({ s, d, ro }: { s: State; d: (a: Action) => void; ro: boolean }) {
  const parts = transcriptParts(s);
  const dr = s.draft;
  const stale = dr && !draftUsable(dr);
  return (
    <div className="tx" style={{ padding: 14 }}>
      {stale && (
        <div className="banner warn" style={{ margin: "0 0 12px" }} role="alert" data-testid="stale-banner">
          <span className="grow"><b>The transcript changed after this draft was made.</b> The draft can’t be signed until you choose: regenerate it, restore the original transcript, or keep the draft as written.</span>
          <button id="transcript-banner" className="btn sm" onClick={() => d({ type: "GEN_RETRY" })}>Regenerate draft</button>
          <button className="btn sm" onClick={() => d({ type: "REVERT_TRANSCRIPT" })}>Restore original</button>
          <button className="btn sm" onClick={() => d({ type: "RECONCILE" })}>Keep my draft as written</button>
        </div>
      )}
      {s.gen.status === "failed" && s.gen.kind === "unsupported" && <div className="banner bad" style={{ margin: "0 0 12px" }} role="alert">{s.gen.error}</div>}
      {s.editedTranscript === null ? (
        parts.length === 0 ? <p className="muted">No dictation yet. Start dictation in the right-hand panel.</p>
          : <div>{parts.map((p) => <p key={p.id} className={"seg" + (p.final ? "" : " prov")} style={{ margin: 0 }}><span className="segtag">{p.final ? "Final" : "Provisional"}</span>{p.text}</p>)}</div>
      ) : null}
      {s.editedTranscript !== null && <p className="small muted">You are editing the transcript text. The draft above no longer matches it.</p>}
      {!ro && (parts.length > 0 || s.editedTranscript !== null) && (
        <div style={{ marginTop: 10 }}>
          <label htmlFor="tx-edit" className="small" style={{ fontWeight: 700 }}>Edit transcript text</label>
          <textarea id="tx-edit" value={s.editedTranscript ?? parts.filter((p) => p.final).map((p) => p.text).join(" ")} onChange={(e) => d({ type: "EDIT_TRANSCRIPT", text: e.target.value })} disabled={s.phase === "dictating" || s.phase === "finalizing"} />
        </div>
      )}
    </div>
  );
}

export function NoteEditor({ s, d }: { s: State; d: (a: Action) => void }) {
  const dr: Draft | null = s.draft;
  const ro = s.phase === "signed" || s.sign.status === "submitting";
  const p = patientOf(s).profile;
  const tabs: { id: State["tab"]; label: string }[] = [{ id: "draft", label: "Draft" }, { id: "transcript", label: "Transcript" }, { id: "previous", label: "Previous note" }];
  const onKey = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === s.tab);
    if (e.key === "ArrowRight") d({ type: "SET_TAB", tab: tabs[(i + 1) % 3].id });
    if (e.key === "ArrowLeft") d({ type: "SET_TAB", tab: tabs[(i + 2) % 3].id });
  };
  return (
    <section className="panel" aria-label="Encounter note" data-testid="note">
      <div className="tabs" role="tablist" aria-label="Note views" onKeyDown={onKey}>
        {tabs.map((t) => (
          <button key={t.id} role="tab" id={`tab-${t.id}`} aria-selected={s.tab === t.id} aria-controls="note-panel" tabIndex={s.tab === t.id ? 0 : -1} onClick={() => d({ type: "SET_TAB", tab: t.id })}>
            {t.label}{t.id === "transcript" && dr && !draftUsable(dr) ? " (changed)" : ""}
          </button>
        ))}
      </div>
      <div id="note-panel" role="tabpanel" aria-labelledby={`tab-${s.tab}`}>
        {s.tab === "previous" && (
          <div style={{ padding: 14 }}><div className="meta" style={{ marginBottom: 8 }}><SourceTag source="previous" /><span className="muted small">Read-only. Earlier signed note.</span></div>
            <pre style={{ whiteSpace: "pre-wrap", font: "inherit", margin: 0 }}>{p.previousNote}</pre></div>
        )}
        {s.tab === "transcript" && <TranscriptTab s={s} d={d} ro={ro} />}
        {s.tab === "draft" && (
          !dr ? (
            <div style={{ padding: "28px 18px" }} data-testid="empty-draft">
              <h2 style={{ margin: "0 0 6px", fontSize: 16 }}>No draft yet</h2>
              <p className="muted" style={{ margin: 0 }}>Next step: start dictation in the right-hand panel. When you finish, the note appears here with anything that needs your decision.</p>
              {s.gen.status === "failed" && <div className="banner bad" style={{ margin: "12px 0 0" }} role="alert"><span className="grow">{s.gen.error}</span><button id="gen-retry" className="btn sm" onClick={() => d({ type: "GEN_RETRY" })}>Retry</button></div>}
              {s.gen.status === "running" && <p role="status" className="status">Creating the draft…</p>}
            </div>
          ) : (
            <>
              <div className="notehead">
                <span className="tag assistant">AI draft</span><span className="muted small">revision {dr.revision}</span>
                {dr.keptEdits > 0 && <span className="badge ok">{dr.keptEdits} of your edits kept</span>}
                <button className="link small" onClick={() => d({ type: "DIALOG", dialog: "history" })}><Icon n="history" size={14} /> Edit history ({dr.history.length})</button>
                <span style={{ flex: 1 }} />
                <span className="small muted">Entries are dictated unless tagged.</span>
              </div>
              {s.gen.status === "failed" && <div className="banner bad" style={{ margin: 12 }} role="alert"><span className="grow">{s.gen.error}</span><button id="gen-retry" className="btn sm" onClick={() => d({ type: "GEN_RETRY" })}>Retry</button></div>}
              {!draftUsable(dr) && <div className="banner warn" style={{ margin: 12 }}><span className="grow">The transcript changed after this draft was made. Open the Transcript tab to regenerate, restore or keep it.</span><button className="btn sm" onClick={() => d({ type: "SET_TAB", tab: "transcript" })}>Go to transcript</button></div>}
              <section className="ap" aria-label="Assessment and plan">
                <TextField s={s} d={d} k="assessment" label="Assessment" multiline ro={ro} />
                <TextField s={s} d={d} k="plan" label="Plan" multiline ro={ro} />
                <TextField s={s} d={d} k="follow_up" label="Follow-up" ro={ro} />
                {dr.review.filter((x) => x.field === "follow_up" || x.field === "plan" || x.field === "assessment").map((r) => <div key={r.id} style={{ padding: "0 14px 12px" }}><ReviewItemView s={s} d={d} item={r} /></div>)}
              </section>
              <ExamTable s={s} d={d} ro={ro} />
            </>
          )
        )}
      </div>
    </section>
  );
}
