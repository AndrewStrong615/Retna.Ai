import { useState, type FormEvent } from 'react'
import { ImagePlus, Upload, FileSpreadsheet, Download } from 'lucide-react'
import { Modal, btn, downloadCsv } from './ui.tsx'
import type { Eye, Scan } from './data.ts'
import { parseCsv, matchRows, COLS, norm } from './importcsv.ts'

// Imported scans: fundus photos already saved on a computer or camera (JPEG/PNG), added by hand.
// They live in this browser's localStorage only (demo, no server). No AI runs here, so each eye is marked
// "unsure" until a clinician grades it, and imported scans are never billed as CPT 92229.
const KEY = 'aetheris.imported'
const MAX_PX = 1024 // photos are shrunk so a few fit in localStorage (~5 MB in most browsers)

export function loadImported(): Scan[] {
  try {
    // JSON turns dates into text: turn every ISO timestamp back into a Date (scan time, sign-off, contacts, second opinion).
    // A date of birth (YYYY-MM-DD, no time) stays text.
    return JSON.parse(localStorage.getItem(KEY) ?? '[]', (_, v) => (typeof v === 'string' && /^\d{4}-\d\d-\d\dT/.test(v) ? new Date(v) : v)) as Scan[]
  } catch { return [] }
}
export function saveImported(all: Scan[]): boolean {
  try { localStorage.setItem(KEY, JSON.stringify(all.filter((s) => s.imported))); return true } catch { return false }
}

// Read a picture file and return it as a JPEG data URL no larger than MAX_PX on its long side.
export function shrink(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      const k = Math.min(1, MAX_PX / Math.max(img.width, img.height))
      const c = document.createElement('canvas')
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k)
      c.getContext('2d')!.drawImage(img, 0, 0, c.width, c.height)
      URL.revokeObjectURL(url)
      resolve(c.toDataURL('image/jpeg', 0.9))
    }
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('not a picture')) }
    img.src = url
  })
}

const eyeFrom = (image: string): Eye => ({
  result: 'unsure', finding: 'Imported photo, not screened by a scanner: needs human grading', gradability: 0, seed: 1, lesions: 0, image,
})

const input = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15'

function PhotoPick({ label, value, onPick }: { label: string; value?: string; onPick: (f: File) => void }) {
  const [over, setOver] = useState(false)
  return (
    <label onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files[0]; if (f) onPick(f) }}
      className={`flex aspect-square cursor-pointer flex-col items-center justify-center gap-1 overflow-hidden rounded-lg border-2 border-dashed text-center text-xs text-slate-500 ${over ? 'border-teal-600 bg-teal-50' : 'border-slate-200 hover:bg-slate-50'}`}>
      {value ? <img src={value} alt={`${label} photo`} className="size-full bg-black object-contain" /> : <>
        <ImagePlus className="size-6 text-slate-400" aria-hidden />
        <span className="font-medium text-slate-700">{label}</span>
        <span>Choose or drop a photo</span>
      </>}
      <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; if (f) onPick(f) }} />
    </label>
  )
}

const newScan = (r: { name: string; dob: string; sex: 'F' | 'M'; mrn: string; taken?: Date }, od: string, os: string, operator: string, n = 0): Scan => ({
  id: `T-imp-${Date.now().toString(36)}-${n}`, name: r.name, mrn: r.mrn || 'IMP-' + (Date.now() + n).toString().slice(-6),
  dob: r.dob, sex: r.sex, time: r.taken ?? new Date(), od: eyeFrom(od), os: eyeFrom(os),
  ehr: 'review', referral: 'none', operator, device: 'Imported photos', imported: true,
})

export function ImportModal({ onClose, onImport, operator }: { onClose: () => void; onImport: (s: Scan[]) => void; operator: string }) {
  const [tab, setTab] = useState<'one' | 'many'>('one')
  return (
    <Modal title="Import saved photos" onClose={onClose} wide={tab === 'many'}>
      <div className="flex gap-1 border-b border-slate-200 px-5 pt-3" role="tablist">
        {([['one', 'One patient'], ['many', 'Many, from your system']] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === k ? 'border-teal-600 font-medium text-slate-900' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>{l}</button>
        ))}
      </div>
      {tab === 'one' ? <One onClose={onClose} onImport={onImport} operator={operator} /> : <Many onClose={onClose} onImport={onImport} operator={operator} />}
    </Modal>
  )
}

type Props = { onClose: () => void; onImport: (s: Scan[]) => void; operator: string }

function One({ onClose, onImport, operator }: Props) {
  const [f, setF] = useState({ name: '', dob: '', sex: 'F' as 'F' | 'M', mrn: '', taken: new Date().toISOString().slice(0, 16) })
  const [od, setOd] = useState<string>()
  const [os, setOs] = useState<string>()
  const [err, setErr] = useState('')
  const pick = (set: (v: string) => void) => (file: File) => shrink(file).then(set, () => setErr('That file is not a picture this browser can open (use JPEG or PNG).'))

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!f.name.trim() || !f.dob) return setErr('Enter the patient’s name and date of birth.')
    if (new Date(f.dob) > new Date()) return setErr('Date of birth is in the future.')
    if (!od || !os) return setErr('Add a photo for both eyes (OD right, OS left).')
    onImport([newScan({ ...f, name: f.name.trim(), mrn: f.mrn.trim(), taken: f.taken ? new Date(f.taken) : undefined }, od, os, operator)])
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4 p-5">
      <p className="text-xs text-slate-500">Add fundus photos already saved on this device. They stay in this browser only (demo).
        No AI answer is given: the scan goes to the queue as “Unsure” for a clinician to grade.</p>
      <div className="grid grid-cols-2 gap-3">
        <PhotoPick label="OD (right eye)" value={od} onPick={pick(setOd)} />
        <PhotoPick label="OS (left eye)" value={os} onPick={pick(setOs)} />
      </div>
      <label className="block"><span className="mb-1 block text-sm font-medium text-slate-700">Patient name</span>
        <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={input} /></label>
      <div className="grid grid-cols-2 gap-3">
        <label className="block"><span className="mb-1 block text-sm font-medium text-slate-700">Date of birth</span>
          <input type="date" value={f.dob} onChange={(e) => setF({ ...f, dob: e.target.value })} className={input} /></label>
        <label className="block"><span className="mb-1 block text-sm font-medium text-slate-700">Sex</span>
          <select value={f.sex} onChange={(e) => setF({ ...f, sex: e.target.value as 'F' | 'M' })} className={input}><option value="F">Female</option><option value="M">Male</option></select></label>
        <label className="block"><span className="mb-1 block text-sm font-medium text-slate-700">MRN <span className="font-normal text-slate-400">(optional)</span></span>
          <input value={f.mrn} onChange={(e) => setF({ ...f, mrn: e.target.value })} className={input} /></label>
        <label className="block"><span className="mb-1 block text-sm font-medium text-slate-700">Photo taken</span>
          <input type="datetime-local" value={f.taken} onChange={(e) => setF({ ...f, taken: e.target.value })} className={input} /></label>
      </div>
      {err && <p role="alert" className="text-sm text-red-600">{err}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className={btn.secondary}>Cancel</button>
        <button type="submit" className={btn.primary}><Upload className="size-4" /> Add to queue</button>
      </div>
    </form>
  )
}

// Many patients at once: the clinic exports a list from its own EHR / PACS (CSV) plus the photo files, and we match them.
function Many({ onClose, onImport, operator }: Props) {
  const [table, setTable] = useState<string[][]>()
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const rows = table && table.length > 1 ? matchRows(table, files) : []
  const ok = rows.filter((r) => !r.problem)

  const readCsv = async (f?: File) => {
    if (!f) return
    const t = parseCsv(await f.text())
    setErr(t.length < 2 ? 'That file has no rows under its header.' : !t[0].some((h) => COLS.name.includes(norm(h))) ? 'No “name” column found (see the template).' : '')
    setTable(t)
  }
  const go = async () => {
    setBusy(true)
    try {
      const scans: Scan[] = []
      for (const [n, r] of ok.entries()) scans.push(newScan(r, await shrink(r.od!), await shrink(r.os!), operator, n))
      onImport(scans)
    } catch { setErr('One of the photos could not be opened (use JPEG or PNG).') } finally { setBusy(false) }
  }

  return (
    <div className="space-y-4 p-5">
      <p className="text-xs text-slate-500">Export a patient list from your own system (EHR or PACS) as CSV, with one row per patient and the
        file names of the right (OD) and left (OS) photos, then add the photos. Nothing is uploaded: everything stays in this browser (demo).</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className={`${btn.secondary} cursor-pointer py-3`}>
          <FileSpreadsheet className="size-4" /> {table ? `${Math.max(0, table.length - 1)} rows in the list` : '1. Choose the patient list (CSV)'}
          <input type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => readCsv(e.target.files?.[0])} />
        </label>
        <label className={`${btn.secondary} cursor-pointer py-3`}>
          <ImagePlus className="size-4" /> {files.length ? `${files.length} photos chosen` : '2. Choose the photos'}
          <input type="file" multiple accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => setFiles([...(e.target.files ?? [])])} />
        </label>
      </div>
      <button type="button" className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 hover:underline"
        onClick={() => downloadCsv('aetheris_import_template.csv', [['name', 'dob', 'sex', 'mrn', 'od_file', 'os_file', 'date'],
          ['Jane Doe', '1961-04-02', 'F', 'MRN-1001', 'jane_doe_od.jpg', 'jane_doe_os.jpg', '2026-12-01 09:30']])}>
        <Download className="size-3.5" /> Template CSV (column names from most systems also work)
      </button>
      {err && <p role="alert" className="text-sm text-red-600">{err}</p>}
      {rows.length > 0 && (
        <div className="max-h-64 overflow-auto rounded-lg border border-slate-200">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-slate-50 text-left text-slate-500"><tr><th className="px-3 py-2 font-medium">Row</th><th className="px-3 py-2 font-medium">Patient</th><th className="px-3 py-2 font-medium">DOB</th><th className="px-3 py-2 font-medium">Status</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r) => (
                <tr key={r.line}><td className="px-3 py-1.5 text-slate-400">{r.line}</td><td className="px-3 py-1.5">{r.name || '—'}</td><td className="px-3 py-1.5">{r.dob}</td>
                  <td className={`px-3 py-1.5 ${r.problem ? 'text-red-600' : 'text-green-700'}`}>{r.problem ?? 'Ready'}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {rows.length > 0 && <span className="mr-auto text-xs text-slate-500">{ok.length} of {rows.length} ready{rows.length > ok.length ? ', rows with a problem are skipped' : ''}</span>}
        <button type="button" onClick={onClose} className={btn.secondary}>Cancel</button>
        <button type="button" onClick={go} disabled={!ok.length || busy} className={btn.primary}><Upload className="size-4" /> {busy ? 'Importing…' : `Import ${ok.length || ''} patients`}</button>
      </div>
    </div>
  )
}
