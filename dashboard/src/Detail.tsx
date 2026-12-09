// The scan workspace: both eyes on the left (image modes, heat map, brightness/contrast),
// the AI result, codes, note and actions on the right. Report and referral open as modals.
import { useEffect, useRef, useState } from 'react'
import { X, FileDown, Send, History, UserRoundCheck, Languages, RotateCcw, CircleAlert, CircleCheck, CircleHelp, Printer, Copy, Lock, Check, ChevronLeft, ChevronRight, ZoomIn, ZoomOut, Maximize2, PenLine } from 'lucide-react'
import { Retina, type Mode } from './Retina.tsx'
import { overall, age, fmtDate, fmtTime, RESULT_TEXT, RETAKE_FIX, SPECIALISTS, BILL_RATE, history, nextScreen, eyesDisagree, type Scan, type Eye, type Result } from './data.ts'
import { Badge, EhrStatus, Modal, btn, card, download, ExportMenu } from './ui.tsx'
import { exportFhir } from './fhir.ts'
import { LetterModal } from './Letter.tsx'
import { DEFAULT_PREFS, type Prefs } from './Account.tsx'

const REVIEWERS = ['Dr. R. Iyer, MD', 'Dr. M. Feldman, DO', 'J. Park, NP']

const BANNER: Record<Result, { title: string; tone: string; icon: typeof CircleAlert }> = {
  refer: { title: 'Positive for referable diabetic retinopathy', tone: 'border-red-200 bg-red-50 text-red-800', icon: CircleAlert },
  clear: { title: 'Negative for referable diabetic retinopathy', tone: 'border-green-200 bg-green-50 text-green-800', icon: CircleCheck },
  unsure: { title: 'Unsure: refer for human grading', tone: 'border-amber-200 bg-amber-50 text-amber-900', icon: CircleHelp },
  retake: { title: 'Ungradable: retake or refer', tone: 'border-amber-200 bg-amber-50 text-amber-900', icon: RotateCcw },
}
const PLAN: Record<Result, string> = {
  refer: 'Refer to ophthalmology for a dilated eye exam. Patient informed of the result.',
  clear: 'Rescreen in 12 months. Continue routine diabetes care.',
  unsure: 'Refer for human grading or a dilated eye exam.',
  retake: 'Retake today (try 850 nm NIR mode, or dilate); refer if still ungradable.',
}
// CPT 92229 = point-of-care AUTOMATED analysis: not for ungradable scans, nor for imported photos the device never read.
export const codes = (r: Result, imported = false) => ({
  cpt: r === 'retake' || imported ? null : '92229',
  icd: r === 'refer' || r === 'unsure' ? 'E11.319' : 'E11.9',
  icdText: r === 'refer' || r === 'unsure'
    ? 'Type 2 diabetes mellitus with unspecified diabetic retinopathy without macular edema'
    : 'Type 2 diabetes mellitus without complications',
})

function summary(s: Scan) {
  const ov = overall(s)
  const hits = ([['OD', s.od], ['OS', s.os]] as const).filter(([, e]) => e.result === ov)
  if (ov === 'clear') return 'No referable diabetic retinopathy in either eye.'
  return hits.map(([side, e]) => `${e.finding} in ${side}`).join('; ')
}

const grad = (e: Eye) => (e.image ? 'gradability not measured' : `gradability ${e.gradability}/100`)
function noteFor(s: Scan) {
  const ov = overall(s)
  return (s.imported
    ? `Fundus photos of both eyes imported from file (not taken or read by an Aetheris scanner), added by ${s.operator}.
Clinician grading: ${RESULT_TEXT[ov].long}.`
    : `Point-of-care non-mydriatic retinal imaging of both eyes with the Aetheris handheld (${s.device}), operator ${s.operator}.
Autonomous AI result: ${RESULT_TEXT[ov].long}.`) + `
OD: ${s.od.finding} (${grad(s.od)}).
OS: ${s.os.finding} (${grad(s.os)}).
Plan: ${PLAN[ov]}`
}

interface DetailProps {
  scan: Scan; clinic: string; onClose: () => void; update: (p: Partial<Scan>) => void
  nav: string[]; onNav: (id: string) => void; notify: (m: string) => void; prefs?: Prefs
}

export function Detail({ scan, clinic, onClose, update, nav, onNav, notify, prefs = DEFAULT_PREFS }: DetailProps) {
  const [mode, setMode] = useState<Mode>(prefs.mode)
  const [heat, setHeat] = useState(prefs.heat)
  const [bright, setBright] = useState(1)
  const [contrast, setContrast] = useState(1)
  const [note, setNote] = useState(() => noteFor(scan))
  const [reviewer, setReviewer] = useState(scan.signed?.by ?? REVIEWERS[0])
  const [read, setRead] = useState<Result>(scan.overread ?? overall(scan)) // the clinician's own answer (over-read)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 }) // percent of the tile, shared by both eyes (linked view)
  const pos = nav.indexOf(scan.id)
  const go = (d: number) => { const id = nav[pos + d]; if (id) onNav(id) }
  const zoomTo = (z: number) => {
    const c = Math.min(4, Math.max(1, z)), lim = 50 - 50 / c
    setZoom(c)
    setPan((p) => ({ x: Math.max(-lim, Math.min(lim, p.x)), y: Math.max(-lim, Math.min(lim, p.y)) }))
  }
  // Save each eye as a PNG exactly as shown (image mode, heat map, brightness/contrast; no zoom), 1024 px.
  const saveImages = async () => {
    const day = scan.time.toISOString().slice(0, 10)
    for (const fig of document.querySelectorAll<HTMLElement>('[data-eye]')) {
      const svg = fig.querySelector('svg')!.cloneNode(true) as SVGSVGElement
      svg.setAttribute('width', '1024'); svg.setAttribute('height', '1024'); svg.removeAttribute('style') // applied below instead
      const img = new Image()
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(svg))
      await img.decode()
      const c = document.createElement('canvas'); c.width = c.height = 1024
      const ctx = c.getContext('2d')!
      ctx.filter = `brightness(${bright}) contrast(${contrast})` // the on-screen sliders are a CSS filter on the picture
      ctx.drawImage(img, 0, 0, 1024, 1024)
      download(`${scan.name.replace(/[^\w-]+/g, '_')}_${fig.dataset.eye}_${mode}_${day}.png`, c.toDataURL('image/png'))
    }
    notify('Eye images downloaded')
  }

  // "Download signed report": the review is signed first (if not yet), then the report opens.
  const openReport = () => {
    if (!scan.signed) {
      update({ signed: { by: reviewer, at: new Date() }, ehr: scan.ehr === 'review' ? 'pending' : scan.ehr, ...(!scan.imported && { overread: read }) })
      notify(`Review signed by ${reviewer}`)
    }
    setModal('report')
  }
  const [modal, setModal] = useState<'report' | 'referral' | 'second' | 'letter' | null>(null)
  const visits = history(scan)
  const [compare, setCompare] = useState(false) // show the last visit above today's eyes, new lesions ringed
  const plan = nextScreen(scan)
  const ov = overall(scan)
  const b = BANNER[ov]
  const c = codes(ov, scan.imported)

  useEffect(() => {
    if (modal) return // the open modal handles Escape first
    const k = (e: KeyboardEvent) => {
      if (e.key === 'Escape') return onClose()
      if ((e.target as HTMLElement).closest('input, textarea, select')) return // typing, not navigating
      if (e.key === 'j' || e.key === 'ArrowRight') go(1)
      if (e.key === 'k' || e.key === 'ArrowLeft') go(-1)
      if (e.key === '+' || e.key === '=') zoomTo(zoom + 0.5)
      if (e.key === '-') zoomTo(zoom - 0.5)
      if (e.key === 'h') setHeat((h) => !h)
    }
    addEventListener('keydown', k)
    return () => removeEventListener('keydown', k)
  })

  const modes: [Mode, string][] = [['color', 'Color'], ['redfree', 'Red-free (green)'], ['nir', '850 nm NIR (cataract)']]

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/40" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section role="dialog" aria-modal aria-label={`Scan review: ${scan.name}`} className="flex h-full w-full max-w-[1280px] flex-col bg-slate-50 shadow-2xl">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-slate-200 bg-white px-5 py-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-semibold tracking-tight">{scan.name}</h2>
              <Badge result={ov} />
            </div>
            <p className="text-sm text-slate-500">
              {scan.mrn} · {age(scan.dob)} y {scan.sex} · DOB {fmtDate(new Date(scan.dob + 'T00:00:00'))} · Scanned {fmtDate(scan.time)} {fmtTime(scan.time)} · {scan.device}
            </p>
          </div>
          <div className="ml-auto flex items-center gap-3">
            <EhrStatus ehr={scan.ehr} />
            <div className="flex items-center rounded-lg border border-slate-200">
              <button onClick={() => go(-1)} disabled={pos <= 0} className="rounded-l-lg p-2 text-slate-600 hover:bg-slate-50 disabled:opacity-30" aria-label="Previous patient (K)"><ChevronLeft className="size-4" /></button>
              <span className="border-x border-slate-200 px-2.5 text-xs text-slate-500 tabular-nums">{pos + 1} of {nav.length}</span>
              <button onClick={() => go(1)} disabled={pos >= nav.length - 1} className="rounded-r-lg p-2 text-slate-600 hover:bg-slate-50 disabled:opacity-30" aria-label="Next patient (J)"><ChevronRight className="size-4" /></button>
            </div>
            <button onClick={onClose} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100" aria-label="Close"><X className="size-5" /></button>
          </div>
        </header>

        <div className="grid flex-1 gap-4 overflow-y-auto p-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] lg:p-5">
          {/* Left: fundus viewer */}
          <div className="flex flex-col gap-3 self-start rounded-xl bg-slate-950 p-3 text-slate-200 sm:p-4">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-lg bg-slate-800/80 p-0.5" role="group" aria-label="Image mode">
                {modes.map(([m, label]) => (
                  <button key={m} onClick={() => setMode(m)} aria-pressed={mode === m}
                    className={`rounded-md px-2.5 py-1.5 text-xs font-medium ${mode === m ? 'bg-slate-100 text-slate-900' : 'text-slate-300 hover:text-white'}`}>{label}</button>
                ))}
              </div>
              <div className="flex items-center rounded-lg bg-slate-800/80 p-0.5 text-slate-300" role="group" aria-label="Zoom">
                <button onClick={() => zoomTo(zoom - 0.5)} disabled={zoom <= 1} className="rounded-md p-1.5 hover:text-white disabled:opacity-30" aria-label="Zoom out"><ZoomOut className="size-3.5" /></button>
                <span className="w-9 text-center text-xs tabular-nums">{Math.round(zoom * 100)}%</span>
                <button onClick={() => zoomTo(zoom + 0.5)} disabled={zoom >= 4} className="rounded-md p-1.5 hover:text-white disabled:opacity-30" aria-label="Zoom in"><ZoomIn className="size-3.5" /></button>
                <button onClick={() => zoomTo(1)} className="rounded-md p-1.5 hover:text-white" aria-label="Fit"><Maximize2 className="size-3.5" /></button>
              </div>
              <label className="ml-auto flex cursor-pointer items-center gap-2 text-xs font-medium">
                <input type="checkbox" checked={heat} onChange={(e) => setHeat(e.target.checked)} className="peer sr-only" />
                <span className="relative h-5 w-9 rounded-full bg-slate-700 transition peer-checked:bg-teal-600 peer-focus-visible:outline-2 peer-focus-visible:outline-teal-400 after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-white after:transition peer-checked:after:translate-x-4" />
                AI lesion heat map
              </label>
            </div>

            {compare && visits[0] && (
              <div className="grid grid-cols-2 gap-3 opacity-90">
                {([['OD', `Last visit · ${fmtDate(visits[0].time)}`, visits[0].od], ['OS', `Last visit · ${fmtDate(visits[0].time)}`, visits[0].os]] as const).map(([side, label, e]) => (
                  <EyePanel key={side} side={side} label={label} eye={e} mode={mode} heat={false} bright={bright} contrast={contrast}
                    zoom={zoom} pan={pan} setPan={setPan} onDouble={() => zoomTo(zoom >= 2.5 ? 1 : 2.5)} />
                ))}
              </div>
            )}
            <div className="grid grid-cols-2 gap-3">
              {([['OD', 'Right eye', scan.od, visits[0]?.od], ['OS', 'Left eye', scan.os, visits[0]?.os]] as const).map(([side, label, e, before]) => (
                <EyePanel key={side} side={side} label={compare ? 'Today' : label} eye={e} mode={mode} heat={heat} bright={bright} contrast={contrast}
                  zoom={zoom} pan={pan} setPan={setPan} onDouble={() => zoomTo(zoom >= 2.5 ? 1 : 2.5)} newFrom={compare && before ? before.lesions : undefined} />
              ))}
            </div>
            {visits.length > 0 && (
              <div className="rounded-lg border border-slate-800 p-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-medium text-slate-200"><History className="size-3.5" /> Change over time</span>
                  <button onClick={() => setCompare(!compare)} aria-pressed={compare} className="rounded-md bg-slate-800 px-2.5 py-1 font-medium hover:bg-slate-700">{compare ? 'Hide last visit' : 'Compare with last visit'}</button>
                </div>
                <table className="mt-2 w-full text-left text-slate-300">
                  <thead className="text-slate-500"><tr><th className="py-1 font-normal">Visit</th><th className="font-normal">OD</th><th className="font-normal">OS</th></tr></thead>
                  <tbody>
                    {[{ time: scan.time, od: scan.od, os: scan.os }, ...visits].map((v, i) => (
                      <tr key={i} className="border-t border-slate-800">
                        <td className="py-1">{i === 0 ? 'Today' : fmtDate(v.time)}</td>
                        {[v.od, v.os].map((e, k) => <td key={k}>{RESULT_TEXT[e.result].short} <span className="text-slate-500">· {e.lesions} spots</span></td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {compare && <p className="mt-2 text-slate-400"><span className="text-cyan-400">Cyan rings</span>: spots that were not there at the last visit ({Math.max(0, scan.od.lesions - visits[0].od.lesions)} OD, {Math.max(0, scan.os.lesions - visits[0].os.lesions)} OS).</p>}
              </div>
            )}

            {heat && (
              <div className="flex items-center gap-3 text-xs text-slate-400">
                <span>Low</span>
                <span className="h-1.5 w-32 rounded-full" style={{ background: 'linear-gradient(90deg,#1e1b4b,#4c1d95,#ef4444,#fde047)' }} />
                <span>High</span>
                <span className="ml-auto text-right">Where the AI found evidence. A visual aid, not a lesion map.</span>
              </div>
            )}

            <div className="grid gap-3 border-t border-slate-800 pt-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
              <Slider label="Brightness" value={bright} onChange={setBright} />
              <Slider label="Contrast" value={contrast} onChange={setContrast} />
              <button onClick={() => { setBright(1); setContrast(1) }} className="rounded-md px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800">Reset</button>
            </div>
            <p className="hidden text-[11px] text-slate-500 lg:block">Double-click an eye to zoom, drag to pan (both eyes move together). Keys: J / K next / previous patient, H heat map, + / − zoom, Esc close.</p>
          </div>

          {/* Right: AI result, codes, note, actions */}
          <div className="flex flex-col gap-4">
            <div className={`flex gap-3 rounded-xl border p-4 ${b.tone}`}>
              <b.icon className="mt-0.5 size-5 shrink-0" aria-hidden />
              <div>
                <div className="font-semibold">{b.title}</div>
                <div className="mt-0.5 text-sm opacity-90">{summary(scan)}</div>
                <div className="mt-2 text-xs opacity-75">{scan.imported ? 'Imported photos · graded by a clinician, not by the device' : `Aetheris on-device AI (rig1) · both eyes graded in ${38 + (scan.od.seed % 17)} s`}</div>
              </div>
            </div>
            {(['od', 'os'] as const).filter((k) => scan[k].result === 'retake' && scan[k].reason).map((k) => (
              <div key={k} className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm">
                <div className="font-medium">{k.toUpperCase()} unreadable: {RETAKE_FIX[scan[k].reason!].label}</div>
                <div className="mt-0.5 text-slate-600">Next step: {RETAKE_FIX[scan[k].reason!].next}</div>
              </div>
            ))}
            {eyesDisagree(scan) && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                <div className="font-medium">Other-eye check: the two eyes disagree more than usual <Preview /></div>
                <div className="mt-0.5">DR is usually in both eyes. Look at the {scan.od.result === 'clear' ? 'OD' : 'OS'} photo again, or treat this patient as unsure.</div>
              </div>
            )}
            {scan.second && (
              <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">Second opinion · {scan.second.reader}</span>
                  {scan.second.grade ? <Badge result={scan.second.grade} /> : <span className="text-xs text-slate-500">Waiting for the read…</span>}
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  Sent {fmtTime(scan.second.sent)}{scan.second.at && ` · read ${fmtTime(scan.second.at)}`}{scan.second.grade && (scan.second.grade === ov ? ' · agrees with the AI' : ' · differs from the AI: saved for the learning loop')}
                </div>
              </div>
            )}
            {scan.flagged && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
                Flagged for retake. The scanner will ask for this patient again on its next sync.
              </div>
            )}

            <div className={card}>
              <div className="grid grid-cols-2 divide-x divide-slate-200 border-b border-slate-200">
                <div className="p-4">
                  <div className="text-xs font-medium text-slate-500">CPT</div>
                  <div className="mt-1 font-mono text-sm font-semibold">{c.cpt ? `CPT ${c.cpt}` : 'Not billable'}</div>
                  <div className="mt-1 text-xs text-slate-500">{c.cpt ? 'Retinal imaging, point-of-care automated analysis and report' : scan.imported ? 'Imported photos are not billed as CPT 92229' : 'Ungradable images are not billed'}</div>
                </div>
                <div className="p-4">
                  <div className="text-xs font-medium text-slate-500">ICD-10</div>
                  <div className="mt-1 font-mono text-sm font-semibold">{c.icd}</div>
                  <div className="mt-1 text-xs text-slate-500">{c.icdText}</div>
                </div>
              </div>
              <div className="p-4">
                <label htmlFor="note" className="text-xs font-medium text-slate-500">Clinical note (auto-filled, editable)</label>
                <textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} rows={6}
                  className="mt-1.5 w-full resize-y rounded-lg border border-slate-200 p-3 text-sm leading-relaxed outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15" />
                <label className="mt-3 flex items-center justify-between gap-3 text-sm">
                  <span className="text-slate-500">Reviewed and signed by</span>
                  <select value={reviewer} onChange={(e) => setReviewer(e.target.value)} disabled={!!scan.signed} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm disabled:bg-slate-50">
                    {REVIEWERS.map((r) => <option key={r}>{r}</option>)}
                  </select>
                </label>
                {!scan.imported && (
                  <label className="mt-2 flex items-center justify-between gap-3 text-sm">
                    <span className="text-slate-500">Over-read: your own answer</span>
                    <select value={read} onChange={(e) => setRead(e.target.value as Result)} disabled={!!scan.signed} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm disabled:bg-slate-50">
                      {(['clear', 'refer', 'unsure', 'retake'] as const).map((r) => <option key={r} value={r}>{r === ov ? `${RESULT_TEXT[r].short} (agree with AI)` : RESULT_TEXT[r].short}</option>)}
                    </select>
                  </label>
                )}
                {scan.signed && (
                  <p className="mt-2 flex items-center gap-1.5 text-xs text-green-700"><PenLine className="size-3.5" /> Signed by {scan.signed.by} at {fmtTime(scan.signed.at)}</p>
                )}
              </div>
            </div>

            {scan.imported && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
                <p className="mb-2 text-xs text-amber-900">Imported photos get no AI answer. Grade each eye yourself:</p>
                <div className="grid grid-cols-2 gap-2">
                  {(['od', 'os'] as const).map((k) => (
                    <label key={k} className="flex flex-col gap-1 text-xs font-medium text-slate-700">{k.toUpperCase()}
                      <select value={scan[k].result} onChange={(e) => {
                        const result = e.target.value as Result
                        const eye = { ...scan[k], result, finding: `Graded by hand: ${RESULT_TEXT[result].long.toLowerCase()}` }
                        update({ [k]: eye }); setNote(noteFor({ ...scan, [k]: eye }))
                      }} className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm font-normal">
                        {(['clear', 'refer', 'unsure', 'retake'] as const).map((r) => <option key={r} value={r}>{RESULT_TEXT[r].short}</option>)}
                      </select>
                    </label>
                  ))}
                </div>
              </div>
            )}
            {!scan.imported && (
              <div className={`${card} divide-y divide-slate-100 text-sm`}>
                <div className="p-4">
                  <div className="text-xs font-medium text-slate-500">Next screening (risk forecast, demo rule)</div>
                  <div className="mt-1 font-semibold">{plan.months ? `In ${plan.months} months · ${fmtDate(new Date(+scan.time + plan.months * 30.44 * 864e5))}` : 'Set by the eye doctor'}</div>
                  <ul className="mt-1 list-disc pl-4 text-xs text-slate-500">{plan.why.map((w) => <li key={w}>{w}</li>)}</ul>
                  {scan.labs && <div className="mt-1 text-xs text-slate-400">On file: HbA1c {scan.labs.a1c}% · {scan.labs.dmYears} y diabetes · BP {scan.labs.sbp} systolic</div>}
                </div>
                <div className="p-4">
                  <div className="text-xs font-medium text-slate-500">Glaucoma suspect <Preview /></div>
                  <div className="mt-1 text-slate-600">No answer yet: the glaucoma model is still being trained. This slot will show it on the same photos.</div>
                </div>
              </div>
            )}
            <div className="flex flex-col gap-2">
              <button className={btn.primary + ' py-2.5'} onClick={openReport} disabled={ov === 'retake'}>
                <FileDown className="size-4" /> Download Signed EHR PDF Report
              </button>
              <button className={(ov === 'refer' ? btn.dark : btn.secondary) + ' py-2.5'} onClick={() => setModal('referral')}>
                <Send className="size-4" /> {scan.referral === 'none' ? 'Send Ophthalmology Referral' : 'Referral sent · send again'}
              </button>
              <button className={btn.secondary + ' py-2.5'} onClick={() => { update({ flagged: !scan.flagged }); notify(scan.flagged ? 'Retake flag removed' : `${scan.name} flagged for retake`) }} aria-pressed={!!scan.flagged}>
                <RotateCcw className="size-4" /> {scan.flagged ? 'Remove retake flag' : 'Flag for Retake'}
              </button>
              <div className="grid grid-cols-2 gap-2">
                <button className={btn.secondary + ' py-2.5'} onClick={() => setModal('second')} disabled={!!scan.second && !scan.second.grade}><UserRoundCheck className="size-4" /> Second opinion</button>
                <button className={btn.secondary + ' py-2.5'} onClick={() => setModal('letter')}><Languages className="size-4" /> Patient letter</button>
              </div>
              <ExportMenu up className="py-2.5" label="Export this scan" items={[
                { label: 'EHR file (FHIR)', hint: "Results for the clinic's own record system", onClick: () => { exportFhir([scan], scan.name.replace(/\W+/g, '_')); notify('FHIR file downloaded: import it into the EHR') } },
                { label: 'Eye images (PNG)', hint: 'Both eyes as shown on screen', onClick: saveImages },
              ]} />
              {ov === 'retake' && <p className="text-xs text-slate-500">No report for an ungradable scan. Retake it, or refer.</p>}
            </div>
          </div>
        </div>
      </section>

      {modal === 'report' && (
        <ReportModal scan={scan} clinic={clinic} note={note} reviewer={reviewer} onClose={() => setModal(null)}
          onExport={() => { update({ ehr: 'exported' }); setModal(null); notify(`Report sent to EHR for ${scan.name}`) }} />
      )}
      {modal === 'letter' && <LetterModal scan={scan} clinic={clinic} onClose={() => setModal(null)} />}
      {modal === 'second' && <SecondModal onClose={() => setModal(null)} onSend={(reader) => {
        const sent = new Date()
        update({ second: { reader, sent } }); setModal(null); notify(`Sent to ${reader} for a second opinion`)
        // Demo: the remote reader answers a few seconds later. Unsure scans get a firm call; otherwise they agree.
        const grade: Result = ov === 'unsure' ? (scan.od.seed % 2 ? 'refer' : 'clear') : ov
        setTimeout(() => { update({ second: { reader, sent, grade, at: new Date() } }); notify(`${reader} read ${scan.name}: ${RESULT_TEXT[grade].short}`) }, 4000)
      }} />}
      {modal === 'referral' && <ReferralModal scan={scan} onClose={() => setModal(null)} onSent={() => { update({ referral: 'sent' }); notify('Encrypted referral link created') }} />}
    </div>
  )
}

interface EyeProps {
  side: string; label: string; eye: Eye; mode: Mode; heat: boolean; bright: number; contrast: number
  zoom: number; pan: { x: number; y: number }; setPan: (p: { x: number; y: number }) => void; onDouble: () => void
  newFrom?: number
}

function EyePanel({ side, label, eye, mode, heat, bright, contrast, zoom, pan, setPan, onDouble, newFrom }: EyeProps) {
  const low = eye.gradability < 60
  const drag = useRef<{ x: number; y: number; px: number; py: number; w: number } | null>(null)
  const lim = 50 - 50 / zoom // furthest pan (percent) that keeps the picture filling the tile
  const clamp = (v: number) => Math.max(-lim, Math.min(lim, v))
  return (
    <figure className="flex flex-col gap-2" data-eye={side}>
      <figcaption className="flex items-center justify-between text-xs">
        <span><span className="font-semibold text-white">{side}</span> <span className="text-slate-400">{label}</span></span>
        <span className={eye.result === 'refer' ? 'text-red-400' : eye.result === 'clear' ? 'text-green-400' : 'text-amber-400'}>{RESULT_TEXT[eye.result].short}</span>
      </figcaption>
      <div className={`touch-none overflow-hidden rounded-lg bg-black ring-1 ring-slate-800 select-none ${zoom > 1 ? 'cursor-grab active:cursor-grabbing' : 'cursor-zoom-in'}`}
        onDoubleClick={onDouble}
        onPointerDown={(e) => { if (zoom > 1) { e.currentTarget.setPointerCapture(e.pointerId); drag.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y, w: e.currentTarget.clientWidth } } }}
        onPointerMove={(e) => { const d = drag.current; if (d) setPan({ x: clamp(d.px + ((e.clientX - d.x) / d.w) * 100 / zoom), y: clamp(d.py + ((e.clientY - d.y) / d.w) * 100 / zoom) }) }}
        onPointerUp={() => { drag.current = null }}>
        <div style={{ transform: `scale(${zoom}) translate(${pan.x}%, ${pan.y}%)`, transition: drag.current ? 'none' : 'transform 120ms ease-out' }}>
          <Retina eye={eye} side={side as 'OD' | 'OS'} mode={mode} heat={heat && eye.result !== 'retake'} brightness={bright} contrast={contrast} className="block aspect-square w-full" newFrom={newFrom} />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-1 text-xs">
        <span className="text-slate-300">{eye.finding}</span>
        <span className={low && !eye.image ? 'text-amber-400' : 'text-slate-400'}>Gradability: {eye.image ? 'not measured' : `${eye.gradability}/100`}</span>
      </div>
    </figure>
  )
}

function Slider({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-slate-400">
      <span className="flex justify-between">{label}<span className="text-slate-300">{Math.round(value * 100)}%</span></span>
      <input type="range" min={0.5} max={1.8} step={0.05} value={value} onChange={(e) => onChange(+e.target.value)} className="accent-teal-500" />
    </label>
  )
}

function ReportModal({ scan, clinic, note, reviewer, onClose, onExport }: { scan: Scan; clinic: string; note: string; reviewer: string; onClose: () => void; onExport: () => void }) {
  const ov = overall(scan)
  const c = codes(ov, scan.imported)
  const signed = scan.signed?.at ?? new Date()
  return (
    <Modal title="EHR report preview" onClose={onClose} wide>
      <div className="max-h-[70vh] overflow-y-auto bg-slate-100 p-4 sm:p-6">
        {/* The printable sheet (print CSS shows only [data-print]). */}
        <article data-print className="relative mx-auto max-w-[680px] overflow-hidden bg-white p-8 text-[13px] leading-relaxed text-slate-900 shadow-sm ring-1 ring-slate-200">
          <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center" aria-hidden>
            <span className="-rotate-30 text-6xl font-bold tracking-widest text-slate-900/[0.06]">DEMO · NOT FOR CLINICAL USE</span>
          </div>
          <header className="flex items-start justify-between border-b-2 border-slate-900 pb-3">
            <div>
              <div className="text-base font-semibold">{clinic}</div>
              <div className="text-xs text-slate-500">1200 Example Ave, Suite 4 · Lakewood · (555) 010-0142</div>
            </div>
            <div className="text-right">
              <div className="font-semibold">Diabetic Retinal Screening Report</div>
              <div className="text-xs text-slate-500">Report {scan.mrn}-{scan.time.toISOString().slice(0, 10).replace(/-/g, '')}</div>
            </div>
          </header>

          <dl className="grid grid-cols-2 gap-x-6 gap-y-1 border-b border-slate-200 py-3 sm:grid-cols-3">
            {[['Patient', scan.name], ['DOB', `${fmtDate(new Date(scan.dob + 'T00:00:00'))} (${age(scan.dob)} y)`], ['Sex', scan.sex], ['MRN', scan.mrn],
              ['Exam date', `${fmtDate(scan.time)} ${fmtTime(scan.time)}`], ['Device', scan.imported ? 'Imported photos (not an Aetheris scan)' : `Aetheris handheld, ${scan.device}`]].map(([k, v]) => (
              <div key={k}><dt className="text-[11px] text-slate-500 uppercase">{k}</dt><dd className="font-medium">{v}</dd></div>
            ))}
          </dl>

          <div className="grid grid-cols-2 justify-items-center gap-4 py-4">
            {([['OD (right)', scan.od, 'OD'], ['OS (left)', scan.os, 'OS']] as const).map(([label, e, side]) => (
              <div key={side} className="w-full max-w-[200px]">
                <Retina eye={e} side={side} className="aspect-square w-full rounded" />
                <div className="mt-1.5 flex justify-between text-xs"><span className="font-semibold">{label}</span><span>Gradability {e.gradability}/100</span></div>
                <div className="text-xs text-slate-600">{e.finding}</div>
              </div>
            ))}
          </div>

          <section className="border-y border-slate-200 py-3">
            <h3 className="text-[11px] font-semibold text-slate-500 uppercase">AI result</h3>
            <p className="mt-1 font-semibold">{RESULT_TEXT[ov].long}</p>
            <p className="text-slate-600">{summary(scan)}</p>
          </section>

          <section className="py-3">
            <h3 className="text-[11px] font-semibold text-slate-500 uppercase">Clinical note</h3>
            <p className="mt-1 whitespace-pre-line">{note}</p>
          </section>

          {c.cpt && <section className="rounded border border-slate-300">
            <h3 className="border-b border-slate-300 bg-slate-50 px-3 py-1.5 text-[11px] font-semibold text-slate-500 uppercase">Billing</h3>
            <table className="w-full text-xs">
              <thead><tr className="text-left text-slate-500"><th className="px-3 py-1.5 font-medium">CPT</th><th className="px-3 py-1.5 font-medium">ICD-10</th><th className="px-3 py-1.5 font-medium">Units</th><th className="px-3 py-1.5 font-medium">POS</th><th className="px-3 py-1.5 text-right font-medium">Charge</th></tr></thead>
              <tbody><tr className="border-t border-slate-200"><td className="px-3 py-1.5 font-mono">{c.cpt}</td><td className="px-3 py-1.5 font-mono">{c.icd}</td><td className="px-3 py-1.5">1</td><td className="px-3 py-1.5">11 (office)</td><td className="px-3 py-1.5 text-right">${BILL_RATE}.00</td></tr></tbody>
            </table>
          </section>}

          <footer className="mt-8 grid grid-cols-2 items-end gap-6">
            <div>
              <div className="border-b border-slate-900 pb-1 font-serif text-lg italic">{reviewer.replace(/,.*/, '')}</div>
              <div className="mt-1 text-xs text-slate-500">Electronically signed: {reviewer} · {fmtDate(signed)} {fmtTime(signed)}</div>
            </div>
            <p className="text-right text-[11px] text-slate-500">Demo document with mock data. Not a medical record, not a real signature. Aetheris is not a cleared medical device.</p>
          </footer>
        </article>
      </div>
      <div className="flex flex-wrap justify-end gap-2 border-t border-slate-200 px-5 py-3">
        <button className={btn.secondary} onClick={() => print()}><Printer className="size-4" /> Print / Save as PDF</button>
        <button className={btn.primary} onClick={onExport} disabled={scan.ehr === 'exported'}>
          <FileDown className="size-4" /> {scan.ehr === 'exported' ? 'Already in EHR' : 'Send to EHR'}
        </button>
      </div>
    </Modal>
  )
}

function token() {
  const b = crypto.getRandomValues(new Uint8Array(18))
  return btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_')
}

function ReferralModal({ scan, onClose, onSent }: { scan: Scan; onClose: () => void; onSent: () => void }) {
  const [to, setTo] = useState(SPECIALISTS[0].id)
  const [urgency, setUrgency] = useState(overall(scan) === 'refer' ? 'Within 4 weeks' : 'Routine')
  const [link, setLink] = useState<{ url: string; code: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const generate = () => {
    setLink({ url: `https://refer.aetheris.example/r/${token()}`, code: String(crypto.getRandomValues(new Uint32Array(1))[0] % 1e6).padStart(6, '0') })
    onSent()
  }
  return (
    <Modal title="Send ophthalmology referral" onClose={onClose}>
      <div className="space-y-4 p-5">
        <fieldset>
          <legend className="text-xs font-medium text-slate-500">Specialist</legend>
          <div className="mt-1.5 space-y-1.5">
            {SPECIALISTS.map((s) => (
              <label key={s.id} className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm ${to === s.id ? 'border-teal-600 bg-teal-50/40' : 'border-slate-200'}`}>
                <input type="radio" name="spec" checked={to === s.id} onChange={() => setTo(s.id)} className="mt-0.5 accent-teal-600" disabled={!!link} />
                <span><span className="font-medium">{s.name}</span><span className="block text-xs text-slate-500">{s.org} · next opening {s.wait}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <label className="flex items-center justify-between text-sm">
          <span className="text-slate-500">Urgency</span>
          <select value={urgency} onChange={(e) => setUrgency(e.target.value)} disabled={!!link} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm">
            {['Routine', 'Within 4 weeks', 'Urgent (this week)'].map((u) => <option key={u}>{u}</option>)}
          </select>
        </label>
        <p className="text-xs text-slate-500">Includes both images, the AI result and the signed report for {scan.name}.</p>

        {!link ? (
          <button className={btn.primary + ' w-full'} onClick={generate}><Lock className="size-4" /> Generate encrypted referral link</button>
        ) : (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center gap-2 text-sm font-medium text-green-700"><Check className="size-4" /> Referral link ready</div>
            <div className="mt-2 flex gap-2">
              <input readOnly value={link.url} className="min-w-0 flex-1 rounded-md border border-slate-200 bg-white px-2 py-1.5 font-mono text-xs" aria-label="Referral link" />
              <button className={btn.secondary + ' px-2.5 py-1.5'} onClick={() => navigator.clipboard?.writeText(link.url).then(() => setCopied(true), () => {})}>
                {copied ? <Check className="size-4" /> : <Copy className="size-4" />}<span className="sr-only">Copy link</span>
              </button>
            </div>
            <p className="mt-2 text-xs text-slate-500">Access code <span className="font-mono font-semibold text-slate-700">{link.code}</span> (send separately) · expires in 14 days</p>
            <p className="mt-1 text-xs text-amber-800">Demo: the link is made up and nothing is sent.</p>
          </div>
        )}
      </div>
    </Modal>
  )
}

const Preview = () => <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 align-middle text-[10px] font-medium tracking-wide text-slate-500 uppercase">Research preview</span>

// Teleretinal second opinion: a remote eye doctor grades the photos and the grade comes back here (demo: simulated).
function SecondModal({ onClose, onSend }: { onClose: () => void; onSend: (reader: string) => void }) {
  const [to, setTo] = useState(SPECIALISTS[0].name)
  return (
    <Modal title="Ask a remote eye doctor" onClose={onClose}>
      <div className="space-y-3 p-5">
        {SPECIALISTS.map((s) => (
          <label key={s.id} className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm ${to === s.name ? 'border-teal-600 bg-teal-50/40' : 'border-slate-200'}`}>
            <input type="radio" name="reader" checked={to === s.name} onChange={() => setTo(s.name)} className="mt-0.5 accent-teal-600" />
            <span><span className="font-medium">{s.name}</span><span className="block text-xs text-slate-500">{s.org}</span></span>
          </label>
        ))}
        <p className="text-xs text-slate-500">Sends both photos and the AI answer. Demo: the read comes back in a few seconds; nothing leaves this browser.</p>
        <button className={btn.primary + ' w-full'} onClick={() => onSend(to)}><UserRoundCheck className="size-4" /> Send for a read</button>
      </div>
    </Modal>
  )
}
