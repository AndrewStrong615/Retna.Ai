// The direction of one measurement of one eye, under its number (lib/encounter/trend.ts). Drawn by itself, nothing to press; everything it shows is also said in words.
import { dateWords } from "@/lib/time";
import type { Line } from "@/lib/encounter/trend";

const short = (v: string) => v.split(" ")[0];   // room for the line of letters only; the letters missed are in the words
export function Trend({ line, eye, label, treatments }: { line: Line; eye: "od" | "os"; label: string; treatments: string[] }) {
  const say = `${label}, ${eye === "od" ? "right" : "left"} eye: ${line.all.map((p) => `${p.v ?? "not measured"} (${p.now ? "this visit" : dateWords(p.date)}${p.amended ? ", note amended later" : ""})`).join(", ")}.`
    + (treatments.length ? ` Treatments: ${treatments.join(", ")}.` : "");
  const dots = line.runs.flat(), X = (x: number) => `${x * 100}%`;
  return (
    <div className={`trend ${eye} ${label.startsWith("vision") ? "va" : ""}`} role="img" aria-label={say} title={say} data-testid={`trend-${label.replace(" ", "-")}-${eye}`}><div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {line.marks.map((x) => <line key={x} className="given" x1={x * 100} x2={x * 100} y1="-18" y2="118" />)}
        {line.runs.map((r) => <polyline key={r[0].x} points={r.map((p) => `${p.x * 100},${p.y * 100}`).join(" ")} />)}
        {dots.map((p) => <line key={p.x} className={"pt" + (p.now ? " now" : "")} x1={p.x * 100} x2={p.x * 100} y1={p.y * 100} y2={p.y * 100} />)}
        {dots.filter((p) => p.amended).map((p) => <line key={p.x} className="pt open" x1={p.x * 100} x2={p.x * 100} y1={p.y * 100} y2={p.y * 100} />)}
      </svg>
      <span className="first" style={{ left: X(line.first.x), top: X(line.first.y) }}>{short(line.first.v)}</span>
      {line.far && <span className={"far " + (line.far.y < line.first.y ? "up" : "down")} style={{ left: X(line.far.x), top: X(line.far.y) }}>{short(line.far.v)}</span>}
    </div></div>);
}
