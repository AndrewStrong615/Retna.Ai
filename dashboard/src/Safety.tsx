// AI safety & quality: is the AI still working at this clinic? Over-read agreement, weekly drift per device,
// ungradable photos per operator, and the same numbers by age and sex. Demo data (see data.ts).
import { TriangleAlert, Download } from 'lucide-react'
import { DEVICES, WEEKS, OPERATOR_QUALITY, RETAKE_FIX, RESULT_TEXT, overall, agreement, drift, age, fmtDate, eyesDisagree,
  type Scan, type Share, type RetakeReason } from './data.ts'
import { Badge, PageTitle, Kpi, strip, th, td, card, btn, downloadCsv } from './ui.tsx'

const SHARES: Share[] = ['refer', 'unsure', 'retake']
const pct = (x: number) => `${Math.round(x * 100)}%`
const KIND = { missed: 'AI cleared, clinician did not', over: 'AI referred, clinician cleared', other: 'Other difference' }
const ADVICE: Record<Share, string> = {
  refer: 'More referrals than usual: check for a new patient group or a camera change, then over-read a sample.',
  unsure: 'More unsure answers: photos may be getting harder to read; over-read a sample.',
  retake: 'More unreadable photos: clean the lens, check the light and the operator; revalidate before trusting answers.',
}

export function Safety({ scans, onOpen, notify }: { scans: Scan[]; onOpen: (id: string) => void; notify: (m: string) => void }) {
  const read = scans.filter((s) => agreement(s))
  const agree = read.filter((s) => agreement(s) === 'agree').length
  const differ = read.filter((s) => agreement(s) !== 'agree').sort((a, b) => Number(agreement(b) === 'missed') - Number(agreement(a) === 'missed') || +b.time - +a.time)
  const alarms = DEVICES.flatMap((d) => SHARES.filter((k) => drift(WEEKS[d.id], k)?.alarm).map((k) => ({ d: d.id, k, ...drift(WEEKS[d.id], k)! })))
  const totalScans = OPERATOR_QUALITY.reduce((a, o) => a + o.scans, 0)
  const sumRetakes = (o: (typeof OPERATOR_QUALITY)[number]) => Object.values(o.retakes).reduce((a, b) => a + b, 0)
  const totalRetakes = OPERATOR_QUALITY.reduce((a, o) => a + sumRetakes(o), 0)
  const groups: [string, (s: Scan) => boolean][] = [
    ['Under 50', (s) => age(s.dob) < 50], ['50 to 64', (s) => age(s.dob) >= 50 && age(s.dob) < 65], ['65 and over', (s) => age(s.dob) >= 65],
    ['Female', (s) => s.sex === 'F'], ['Male', (s) => s.sex === 'M'],
  ]
  const ai = scans.filter((s) => !s.imported)
  // Learning loop: every human read that differs from the AI (over-read at sign-off, or a remote second opinion).
  const corrections = ai.flatMap((s) => [
    ...(agreement(s) && agreement(s) !== 'agree' ? [{ s, by: 'over-read', human: s.overread! }] : []),
    ...(s.second?.grade && s.second.grade !== overall(s) ? [{ s, by: 'second opinion', human: s.second.grade }] : []),
  ])
  const exportCorrections = () => {
    downloadCsv(`ai_corrections_${new Date().toISOString().slice(0, 10)}_DEMO.csv`, [['scan_id', 'date', 'device', 'ai', 'human', 'source', 'od_gradability', 'os_gradability'],
      ...corrections.map(({ s, by, human }) => [s.id, s.time.toISOString().slice(0, 10), s.device, overall(s), human, by, s.od.gradability, s.os.gradability])])
    notify(`${corrections.length} corrections exported`)
  }

  return (
    <>
      <PageTitle title="AI safety & quality" sub="Is the AI still working at this clinic? Checked against clinicians' over-reads and each device's own history" />
      <div className={`${strip} lg:grid-cols-4`}>
        <Kpi label="Clinician agrees with AI" value={read.length ? pct(agree / read.length) : '–'} note={`${agree} of ${read.length} over-reads`} />
        <Kpi label="AI cleared, clinician did not" value={String(differ.filter((s) => agreement(s) === 'missed').length)} note="review these first" />
        <Kpi label="Drift alarms (last week)" value={String(alarms.length)} />
        <Kpi label="Ungradable (30 days)" value={pct(totalRetakes / totalScans)} note={`${totalRetakes} of ${totalScans} scans`} />
      </div>

      {alarms.map((a) => (
        <div key={a.d + a.k} role="alert" className="mb-3 flex gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
          <TriangleAlert className="mt-0.5 size-5 shrink-0" aria-hidden />
          <div><strong className="font-semibold">{a.d}: {RESULT_TEXT[a.k].short.toLowerCase()} answers {pct(a.p)} last week, usually {pct(a.p0)}.</strong> {ADVICE[a.k]}</div>
        </div>
      ))}

      <section className={`${card} mb-5`}>
        <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-semibold">Drift watch: each device's answer mix, last 8 weeks</h2>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/60">
              <tr><th className={th}>Device</th><th className={th}>Scans last week</th>{SHARES.map((k) => <th key={k} className={th}>{RESULT_TEXT[k].short} share</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {DEVICES.map((d) => {
                const w = WEEKS[d.id]
                return (
                  <tr key={d.id}>
                    <td className={`${td} font-medium`}>{d.id}</td>
                    <td className={td}>{w[w.length - 1].n || <span className="text-slate-400">none (device {d.status})</span>}</td>
                    {SHARES.map((k) => {
                      const r = drift(w, k)
                      return (
                        <td key={k} className={td}>
                          <div className="flex items-center gap-3">
                            <Spark vals={w.map((x) => (x.n ? x[k] / x.n : 0))} alarm={!!r?.alarm} label={`${d.id} ${k} share by week`} />
                            {r && <span className={r.alarm ? 'font-medium text-red-700' : 'text-slate-600'}>{pct(r.p)} <span className="text-xs text-slate-400">usual {pct(r.p0)}</span></span>}
                          </div>
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">Alarm: last week's share is more than 3 standard errors away from the same device's earlier weeks. A drift is a reason to check, not proof the AI is wrong.</p>
      </section>

      <section className={`${card} mb-5`}>
        <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-semibold">Where the clinician disagreed with the AI</h2>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/60">
              <tr><th className={th}>Scanned</th><th className={th}>Patient</th><th className={th}>AI</th><th className={th}>Clinician</th><th className={th}>Kind</th><th className={th}>Device</th><th className={th}><span className="sr-only">Open</span></th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {differ.map((s) => {
                const k = agreement(s) as keyof typeof KIND
                return (
                  <tr key={s.id} className="hover:bg-slate-50">
                    <td className={`${td} text-slate-600`}>{fmtDate(s.time)}</td>
                    <td className={td}><div className="font-medium">{s.name}</div><div className="text-xs text-slate-500">{s.mrn}</div></td>
                    <td className={td}><Badge result={overall(s)} /></td>
                    <td className={td}><Badge result={s.overread!} /></td>
                    <td className={`${td} ${k === 'missed' ? 'font-medium text-red-700' : 'text-slate-600'}`}>{KIND[k]}</td>
                    <td className={`${td} text-slate-600`}>{s.device}</td>
                    <td className={`${td} text-right`}><button className={btn.secondary + ' py-1.5'} onClick={() => onOpen(s.id)}>Open</button></td>
                  </tr>
                )
              })}
              {!differ.length && <tr><td colSpan={7} className="px-4 py-8 text-center text-slate-500">No disagreements yet.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">The clinician's read is recorded when a scan is signed (Over-read in the scan workspace).</p>
      </section>

      <div className="mb-5 grid gap-5 2xl:grid-cols-2">
        <section className={card}>
          <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-semibold">Unreadable photos by operator, last 30 days</h2>
          <div className="relative overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 bg-slate-50/60">
                <tr><th className={th}>Operator</th><th className={th}>Scans</th><th className={th}>Ungradable</th><th className={th}>Top reason</th><th className={th}>Rescued same day</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {OPERATOR_QUALITY.map((o) => {
                  const n = sumRetakes(o), rate = n / o.scans, clinicRate = totalRetakes / totalScans
                  const top = (Object.entries(o.retakes) as [RetakeReason, number][]).sort((a, b) => b[1] - a[1])[0][0]
                  // Rescue is only possible when the cause can be fixed on the spot (not a cataract).
                  const fixable = n - o.retakes.cataract
                  return (
                    <tr key={o.op}>
                      <td className={`${td} font-medium`}>{o.op}</td>
                      <td className={td}>{o.scans}</td>
                      <td className={`${td} ${rate > 1.5 * clinicRate ? 'font-medium text-red-700' : ''}`}>{pct(rate)}</td>
                      <td className={`${td} text-slate-600`}>{RETAKE_FIX[top].label}</td>
                      <td className={td}>{fixable ? pct(o.rescued / fixable) : '–'} <span className="text-xs text-slate-400">{o.rescued} of {fixable}</span></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">Red: more than 1.5 times the clinic's rate. Real-world programs lose 20-30% of patients to unreadable photos; coaching and dilation are the usual fixes.</p>
        </section>
        <section className={card}>
          <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-semibold">Why photos were unreadable, and the fix</h2>
          <ul className="divide-y divide-slate-100 text-sm">
            {(Object.keys(RETAKE_FIX) as RetakeReason[]).map((r) => (
              <li key={r} className="flex gap-4 px-4 py-3">
                <span className="w-10 shrink-0 text-right font-semibold">{OPERATOR_QUALITY.reduce((a, o) => a + o.retakes[r], 0)}</span>
                <div><div className="font-medium">{RETAKE_FIX[r].label}</div><div className="text-slate-500">{RETAKE_FIX[r].next}</div></div>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className={card}>
        <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-semibold">Same checks by patient group</h2>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/60">
              <tr><th className={th}>Group</th><th className={th}>Scans</th><th className={th}>Referred by AI</th><th className={th}>Ungradable</th><th className={th}>Clinician agrees</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {groups.map(([g, f]) => {
                const in_ = ai.filter(f), r = in_.filter((s) => agreement(s))
                const share = (res: string) => (in_.length ? pct(in_.filter((s) => overall(s) === res).length / in_.length) : '–')
                return (
                  <tr key={g}>
                    <td className={`${td} font-medium`}>{g}</td>
                    <td className={td}>{in_.length}</td>
                    <td className={td}>{share('refer')}</td>
                    <td className={td}>{share('retake')}</td>
                    <td className={td}>{r.length ? pct(r.filter((s) => agreement(s) === 'agree').length / r.length) : '–'} <span className="text-xs text-slate-400">{r.length} over-read</span></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">AI accuracy can differ between groups (published DR models have varied by ethnicity). Small groups give noisy numbers: look at the counts.</p>
      </section>

      <section className={`${card} mt-5`}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
          <h2 className="text-sm font-semibold">Learning loop <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-slate-500 uppercase">Research preview</span></h2>
          <button className={btn.secondary + ' py-1.5'} onClick={exportCorrections} disabled={!corrections.length}><Download className="size-4" /> Export corrections (CSV)</button>
        </div>
        <div className="grid gap-px bg-slate-100 sm:grid-cols-3">
          <div className="bg-white p-4"><div className="text-2xl font-semibold">{corrections.length}</div><div className="text-xs text-slate-500">human reads that differ from the AI, saved</div></div>
          <div className="bg-white p-4"><div className="text-2xl font-semibold">{corrections.filter((c) => overall(c.s) === 'clear').length}</div><div className="text-xs text-slate-500">of them where the AI said clear</div></div>
          <div className="bg-white p-4"><div className="text-2xl font-semibold">{ai.filter(eyesDisagree).length}</div><div className="text-xs text-slate-500">scans where the two eyes disagree (other-eye check)</div></div>
        </div>
        <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
          Doctors' corrections are kept with the scan. The export is what the model team uses to re-check the AI and, after review, to retrain it
          offline; a new model is only used after it passes validation again. Nothing is sent from this browser.
        </p>
      </section>
    </>
  )
}

// Eight weekly bars of one share, scaled to the largest week; red when the last week raised an alarm.
function Spark({ vals, alarm, label }: { vals: number[]; alarm: boolean; label: string }) {
  const max = Math.max(...vals, 0.01)
  return (
    <div className="flex h-6 items-end gap-0.5" role="img" aria-label={`${label}: ${vals.map(pct).join(', ')}`}>
      {vals.map((v, i) => (
        <div key={i} className={`w-1.5 rounded-sm ${i === vals.length - 1 ? (alarm ? 'bg-red-600' : 'bg-teal-600') : 'bg-slate-300'}`} style={{ height: `${Math.max(8, (v / max) * 100)}%` }} />
      ))}
    </div>
  )
}
