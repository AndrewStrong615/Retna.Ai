import { useState, type FormEvent } from 'react'
import { ImagePlus, Upload } from 'lucide-react'
import { Modal, btn } from './ui.tsx'
import type { Eye, Scan } from './data.ts'

// Imported scans: fundus photos already saved on a computer or camera (JPEG/PNG), added by hand.
// They live in this browser's localStorage only (demo, no server). No AI runs here, so each eye is marked
// "unsure" until a clinician grades it, and imported scans are never billed as CPT 92229.
const KEY = 'aetheris.imported'
const MAX_PX = 1024 // photos are shrunk so a few fit in localStorage (~5 MB in most browsers)

export function loadImported(): Scan[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? '[]') as Scan[]
    // JSON turns dates into text: turn them back.
    return raw.map((s) => ({ ...s, time: new Date(s.time), signed: s.signed && { ...s.signed, at: new Date(s.signed.at) } }))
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

export function ImportModal({ onClose, onImport, operator }: { onClose: () => void; onImport: (s: Scan) => boolean; operator: string }) {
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
    const scan: Scan = {
      id: 'T-imp-' + Date.now().toString(36), name: f.name.trim(), mrn: f.mrn.trim() || 'IMP-' + Date.now().toString().slice(-6),
      dob: f.dob, sex: f.sex, time: f.taken ? new Date(f.taken) : new Date(), od: eyeFrom(od), os: eyeFrom(os),
      ehr: 'review', referral: 'none', operator, device: 'Imported photos', imported: true,
    }
    if (!onImport(scan)) setErr('This browser’s storage is full. Use “Reset demo” in Settings to clear it, then try again.')
  }

  return (
    <Modal title="Import saved photos" onClose={onClose}>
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
    </Modal>
  )
}
