import { patientOf } from "../selectors";
import { Icon } from "../ui/Icons";
import type { Action } from "../reducer";
import type { ReviewItem, State } from "../types";

/** One flagged item, with the dictated words that justify the flag and a real decision. No "dismiss all". */
export function ReviewItemView({ s, d, item }: { s: State; d: (a: Action) => void; item: ReviewItem }) {
  const dr = s.draft!;
  const ro = s.phase === "signed" || s.sign.status === "submitting";
  const resolved = !!item.resolution && dr.fields[item.field]?.value === item.resolution.value;
  const script = patientOf(s).script;
  const quotes = dr.fields[item.field].evidence.map((id) => script[id].text);
  return (
    <div className={"review" + (resolved ? " done" : "")} role="group" aria-label={`Review item: ${item.message}`} data-testid={`review-${item.id}`}>
      <div className="t"><Icon n={resolved ? "check" : "alert"} size={16} />{resolved ? "Resolved" : "Needs your decision"}</div>
      <div>{item.message}</div>
      {resolved ? (
        <p className="small" style={{ margin: "4px 0 0" }}>
          {item.resolution!.kind === "confirm" ? "You kept" : item.resolution!.kind === "remove" ? "You removed the follow-up" : "You set"}{item.resolution!.value ? ` “${item.resolution!.value}”` : ""}.
        </p>
      ) : (
        <>
          {quotes.map((q) => <div key={q} className="q small">“{q}”</div>)}
          <p className="why small">{item.why}</p>
          <div className="choices">
            {item.choices.map((c, i) => (
              <button key={c.label} disabled={ro} id={i === 0 ? `review-${item.id}` : undefined} className={"btn sm" + (c.value === null ? " danger" : "")} onClick={() => d({ type: "RESOLVE", id: item.id, choice: i })}>{c.label}</button>
            ))}
            <span className="small muted" style={{ alignSelf: "center" }}>or edit the field above</span>
          </div>
        </>
      )}
    </div>
  );
}
