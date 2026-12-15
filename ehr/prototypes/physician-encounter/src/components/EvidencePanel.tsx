import { patientOf } from "../selectors";
import { SourceTag, mmss } from "./common";
import type { State } from "../types";

const LABEL = (k: string) => {
  const m = k.match(/^(.*)_(od|os)$/);
  return m ? `${m[2].toUpperCase()} ${m[1].replace(/_/g, " ")}` : k.replace(/_/g, " ");
};

/** "Where did this come from?" for the selected field: the dictated words, the technician, or the physician's edit. */
export function EvidencePanel({ s, onClose }: { s: State; onClose: () => void }) {
  const f = s.selected && s.draft?.fields[s.selected];
  const script = patientOf(s).script;
  return (
    <div className="evidence" role="region" aria-label="Source evidence" aria-live="polite" data-testid="evidence">
      {!f ? null : (
        <>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}><b>Source for {LABEL(f.key)}</b><SourceTag source={f.source} /><span style={{ flex: 1 }} /><button className="link small" onClick={onClose}>Hide</button></div>
          {f.source === "physician" && <p className="small" style={{ margin: "4px 0" }}>You edited this. Originally: {f.originalValue ? `“${f.originalValue}” (${f.originalSource})` : "not documented"}.</p>}
          {f.source === "assistant" && <p className="small" style={{ margin: "4px 0" }}>Worded by the assistant from the dictation below. Edit it if the wording is wrong.</p>}
          {f.source === "previous" && <p className="small" style={{ margin: "4px 0" }}>Carried from the previous signed note. It was not dictated today.</p>}
          {f.evidence.length === 0 && f.source !== "physician" && f.source !== "previous" && <p className="small muted" style={{ margin: "4px 0" }}>No dictated words support this entry.</p>}
          {f.evidence.map((id) => <blockquote key={id} className="small">“{script[id].text}” <span className="muted">dictated at {mmss(script[id].startAt)}</span></blockquote>)}
        </>
      )}
    </div>
  );
}
