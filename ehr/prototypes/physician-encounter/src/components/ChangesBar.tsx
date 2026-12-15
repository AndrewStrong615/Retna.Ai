import { changesSinceLast } from "../changes";
import { fmtDate } from "./common";
import type { State } from "../types";

/** One line under the measurements: what changed since the previous visit first, what did not second. */
export function ChangesBar({ s }: { s: State }) {
  const c = changesSinceLast(s);
  return (
    <div className="changes" data-testid="changes" role="group" aria-label={`Changes since last visit, ${fmtDate(c.since)}`}>
      <span className="lab">Since {fmtDate(c.since)}</span>
      {c.changed.length === 0 && c.notes.length === 0 && <span className="muted">No changes in the values recorded so far.</span>}
      {c.changed.map((x) => <span key={x} className="chg"><span className="sr-only">Changed: </span>{x}</span>)}
      {c.notes.map((x) => <span key={x} className="chg warn">{x}</span>)}
      {c.unchanged.length > 0 && <span className="muted">Unchanged: {c.unchanged.join(", ")}</span>}
    </div>
  );
}
