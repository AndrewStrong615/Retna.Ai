import { CLINICIAN } from "../fixtures";
import { Icon } from "../ui/Icons";

/** Left rail. Only the encounter is real in this preview; the other destinations are present but disabled. */
export function Rail() {
  const disabled = (n: string, label: string) => (
    <button className="nav" aria-disabled="true" aria-label={`${label} (not in this preview)`} title={`${label}: not in this preview`} onClick={(e) => e.preventDefault()}><Icon n={n} /></button>
  );
  return (
    <nav className="rail" aria-label="Primary">
      <div className="mark" aria-hidden="true"><Icon n="eye" size={22} /></div>
      {disabled("list", "Worklist")}
      <button className="nav" aria-current="page" aria-label="Encounter (current)"><Icon n="file" /></button>
      {disabled("image", "Imaging")}
      {disabled("chart", "Reports")}
      <div className="who" title={CLINICIAN.name} aria-label={`Signed in as ${CLINICIAN.name}`}>{CLINICIAN.initials}</div>
    </nav>
  );
}

export function TopBar({ onDemo, demoOpen }: { onDemo: () => void; demoOpen: boolean }) {
  return (
    <header className="topbar">
      <span className="wordmark">Aetheris</span>
      <div className="crumbs" aria-label="Breadcrumb"><span>Worklist</span><span aria-hidden="true">›</span><b aria-current="page">Encounter</b></div>
      <div className="search" title="Search is not part of this preview"><Icon n="search" /><input disabled aria-label="Search (not in this preview)" placeholder="Search patients (not in preview)" /></div>
      <button className="btn sm" onClick={onDemo} aria-expanded={demoOpen} aria-controls="demo-menu" data-demo><Icon n="sliders" size={16} />Demo menu</button>
      <div className="doc"><div className="av" aria-hidden="true">{CLINICIAN.initials}</div><div><div style={{ fontWeight: 600 }}>{CLINICIAN.name}</div><div className="muted small">Ophthalmology</div></div></div>
    </header>
  );
}
