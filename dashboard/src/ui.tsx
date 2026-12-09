import { useEffect, type ReactNode } from 'react'
import { CircleCheck, CircleAlert, CircleHelp, RotateCcw, X, Download, ChevronDown } from 'lucide-react'
import { RESULT_TEXT, type Result, type Ehr } from './data.ts'

const TONE: Record<Result, string> = {
  clear: 'bg-green-50 text-green-700 ring-green-600/20',
  refer: 'bg-red-50 text-red-700 ring-red-600/20',
  unsure: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  retake: 'bg-amber-50 text-amber-800 ring-amber-600/25',
}
const ICON = { clear: CircleCheck, refer: CircleAlert, unsure: CircleHelp, retake: RotateCcw }

export function Badge({ result, long = false }: { result: Result; long?: boolean }) {
  const Icon = ICON[result]
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE[result]}`}>
      <Icon className="size-3.5" aria-hidden />
      {long ? RESULT_TEXT[result].long : RESULT_TEXT[result].short}
    </span>
  )
}

const EHR: Record<Ehr, [string, string]> = {
  exported: ['Exported', 'text-slate-500'],
  pending: ['Pending export', 'text-amber-700'],
  review: ['Needs review', 'text-slate-900'],
}
export function EhrStatus({ ehr }: { ehr: Ehr }) {
  const [t, c] = EHR[ehr]
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium ${c}`}>
      <span className={`size-1.5 rounded-full ${ehr === 'exported' ? 'bg-slate-300' : ehr === 'pending' ? 'bg-amber-500' : 'bg-teal-600'}`} />
      {t}
    </span>
  )
}

export function Modal({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', k)
    return () => removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4 sm:p-8" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal aria-label={title} className={`w-full ${wide ? 'max-w-3xl' : 'max-w-md'} rounded-xl border border-slate-200 bg-white shadow-xl`}>
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="text-sm font-semibold">{title}</h2>
          <button onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close"><X className="size-4" /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export const btn = {
  primary: 'inline-flex items-center justify-center gap-2 rounded-lg bg-teal-600 px-3 py-2 text-sm font-medium text-white hover:bg-teal-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600 disabled:opacity-50',
  dark: 'inline-flex items-center justify-center gap-2 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600',
  secondary: 'inline-flex items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600 disabled:opacity-50',
}
export const card = 'rounded-xl border border-slate-200 bg-white'

// One "Export" button with a short menu of formats, so pages carry one export control instead of a row of them.
// Native <details>: keyboard and screen readers work with no extra code; it closes after a pick or a click outside.
export function ExportMenu({ items, label = 'Export', up = false, className = '' }: {
  items: { label: string; hint: string; onClick: () => void }[]; label?: string; up?: boolean; className?: string
}) {
  return (
    <details className="group relative" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false }}>
      <summary className={`${btn.secondary} w-full cursor-pointer list-none [&::-webkit-details-marker]:hidden ${className}`}>
        <Download className="size-4" /> {label} <ChevronDown className="size-4 text-slate-400 transition group-open:rotate-180" aria-hidden />
      </summary>
      <div className={`absolute z-20 rounded-lg border border-slate-200 bg-white p-1 shadow-lg ${up ? 'inset-x-0 bottom-full mb-1' : 'left-0 top-full mt-1 w-64 sm:left-auto sm:right-0'}`}>
        {items.map((it) => (
          <button key={it.label} type="button" className="block w-full rounded-md px-3 py-2 text-left hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:outline-none"
            onClick={(e) => { it.onClick(); e.currentTarget.closest('details')!.open = false }}>
            <span className="block text-sm font-medium text-slate-800">{it.label}</span>
            <span className="block text-xs text-slate-500">{it.hint}</span>
          </button>
        ))}
      </div>
    </details>
  )
}

// Save text or a picture as a file through a temporary link (no server involved).
export function download(name: string, data: Blob | string) {
  const a = document.createElement('a')
  a.href = typeof data === 'string' ? data : URL.createObjectURL(data)
  a.download = name
  a.click()
  if (typeof data !== 'string') setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
export function downloadCsv(name: string, rows: (string | number)[][]) {
  // Quote every cell, double inner quotes; a leading =+-@ is prefixed with ' so spreadsheets do not run it as a formula.
  const cell = (v: string | number) => `"${String(v).replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`
  download(name, new Blob([rows.map((r) => r.map(cell).join(',')).join('\n')], { type: 'text/csv' }))
}

// Page header, KPI strip and table cell classes shared by the pages.
export function PageTitle({ title, sub, children }: { title: string; sub: string; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-0.5 text-sm text-slate-500">{sub}</p>
      </div>
      {children}
    </div>
  )
}

// KPI strip: one bordered card split by hairlines (the gap shows the grey behind the white cells).
export const strip = 'mb-5 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200'
export function Kpi({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="bg-white px-4 py-3">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-2">
        <span className="text-2xl font-semibold tracking-tight">{value}</span>
        {note && <span className="text-xs text-slate-500">{note}</span>}
      </div>
    </div>
  )
}

export const th = 'px-3 xl:px-4 py-2.5 text-left text-xs font-medium text-slate-500 whitespace-nowrap'
export const td = 'px-3 xl:px-4 py-3 whitespace-nowrap'
