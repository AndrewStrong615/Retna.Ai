import { useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  ScanEye, Archive, Send, Receipt, Cpu, Search, ChevronDown, Check, Download, Printer, Wifi, WifiOff, BatteryCharging, ChevronRight, ArrowUpDown, Phone, ShieldCheck, MessageSquareText, UserSearch, CircleCheck, Settings as Gear, LogOut, ImagePlus,
} from 'lucide-react'
import {
  TODAY_SCANS, ARCHIVE_SCANS, CLINICS, DEVICES, HEDIS, MONTH_BILLABLE, BILL_RATE, RESULT_TEXT,
  overall, age, billingRows, PRIORITY, fmtDate, fmtTime, type Scan, type Result, type Referral,
  DUE_DAYS, due, daysLate, eyesDisagree, CARE_GAPS, CALIB_MIN, toGoal, billable, type Gap,
} from './data.ts'
import { Badge, EhrStatus, Modal, btn, card, downloadCsv, ExportMenu, PageTitle, Kpi, strip, th, td } from './ui.tsx'
import { Safety } from './Safety.tsx'
import { exportFhir } from './fhir.ts'
import { ImportModal, loadImported, saveImported } from './Import.tsx'
import { Detail } from './Detail.tsx'
import { AuthScreen, Settings, store, initials, DEFAULT_PREFS, type User, type Prefs } from './Account.tsx'

type Tab = 'queue' | 'archive' | 'referrals' | 'gaps' | 'safety' | 'billing' | 'fleet' | 'settings'
const TABS: { id: Tab; label: string; icon: typeof ScanEye }[] = [
  { id: 'queue', label: 'Scan Queue (Today)', icon: ScanEye },
  { id: 'archive', label: 'Patient Archive', icon: Archive },
  { id: 'referrals', label: 'Referrals & Follow-up', icon: Send },
  { id: 'gaps', label: 'Care Gaps', icon: UserSearch },
  { id: 'safety', label: 'AI Safety & Quality', icon: ShieldCheck },
  { id: 'billing', label: 'Revenue & HEDIS', icon: Receipt },
  { id: 'fleet', label: 'Device Fleet', icon: Cpu },
  { id: 'settings', label: 'Settings', icon: Gear },
]

export function App() {
  const [user, setUser] = useState(() => store.get<User | null>('user', null))
  const signIn = (u: User) => { store.set('user', u); store.set('profile', u); setUser(u) }
  if (!user) return <AuthScreen onDone={signIn} />
  // Keyed by email so a new sign-in starts with fresh state (tab, clinic, open scan).
  return <Dashboard key={user.email} user={user} onUser={signIn} onSignOut={() => { store.set('user', null); setUser(null) }} />
}

function Dashboard({ user, onUser, onSignOut }: { user: User; onUser: (u: User) => void; onSignOut: () => void }) {
  const [tab, setTab] = useState<Tab>('queue')
  const [clinic, setClinic] = useState(user.clinic)
  const [prefs, setPrefs] = useState(() => store.get<Prefs>('prefs', DEFAULT_PREFS))
  const [scans, setScans] = useState<Scan[]>(() => [...loadImported(), ...TODAY_SCANS, ...ARCHIVE_SCANS])
  const [importing, setImporting] = useState(false)
  // Keep imported scans (and their grades / sign-offs) across reloads; mock scans always start fresh.
  useEffect(() => { saveImported(scans) }, [scans])
  const addImported = (added: Scan[]) => {
    const next = [...added, ...scans]
    setScans(next); setImporting(false); setTab('queue')
    if (added.length === 1) setOpen(added[0].id)
    setToast(saveImported(next) ? `Imported ${added.length === 1 ? `photos for ${added[0].name}` : `${added.length} patients`}`
      : "Imported, but this browser's storage is full: they won't be kept after reload (Reset demo in Settings)")
  }
  const [open, setOpen] = useState<string | null>(null)
  const update = (id: string, patch: Partial<Scan>) => setScans((all) => all.map((s) => (s.id === id ? { ...s, ...patch } : s)))
  const today = scans.filter((s) => s.id.startsWith('T'))
  const openScan = scans.find((s) => s.id === open)
  // Previous / next in the workspace walk the list the scan came from: today's queue in triage order
  // (its default sort), the archive newest first.
  const navList = scans.filter((s) => s.id[0] === open?.[0])
    .sort((a, b) => (open?.[0] === 'T' ? PRIORITY[overall(a)] - PRIORITY[overall(b)] : 0) || +b.time - +a.time).map((s) => s.id)
  const [toast, setToast] = useState<string | null>(null)
  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 3200)
    return () => clearTimeout(t)
  }, [toast])

  return (
    <div className="min-h-dvh">
      <div className="border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-center text-xs text-amber-900">
        <strong className="font-semibold">Demo</strong> · mock patients and data · not for clinical use · Aetheris is not a cleared medical device
      </div>
      <Header clinic={clinic} setClinic={setClinic} user={user} onSettings={() => setTab('settings')} onSignOut={onSignOut} />
      <div className="flex">
        <nav className="sticky top-0 hidden h-[calc(100dvh-6.5rem)] w-60 shrink-0 flex-col gap-0.5 border-r border-slate-200 p-3 xl:flex" aria-label="Main">
          {TABS.map((t) => <NavItem key={t.id} t={t} active={tab === t.id} onClick={() => setTab(t.id)} />)}
          <div className="mt-auto rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-500">
            Answers come from the scanner's on-device AI. A clinician reviews every scan before export.
          </div>
        </nav>
        <main className="min-w-0 flex-1">
          <div className="flex gap-1 overflow-x-auto border-b border-slate-200 px-3 py-2 xl:hidden" aria-label="Main">
            {TABS.map((t) => <NavItem key={t.id} t={t} active={tab === t.id} onClick={() => setTab(t.id)} compact />)}
          </div>
          <div className="mx-auto max-w-7xl p-4 sm:p-6">
            {tab === 'queue' && <Queue scans={today} onOpen={setOpen} onImport={() => setImporting(true)} />}
            {tab === 'archive' && <ArchiveView scans={scans} onOpen={setOpen} />}
            {tab === 'referrals' && <Referrals scans={scans} onOpen={setOpen} update={update} notify={setToast} clinic={clinic} />}
            {tab === 'gaps' && <CareGaps notify={setToast} clinic={clinic} />}
            {tab === 'billing' && <Billing today={today} notify={setToast} onGaps={() => setTab('gaps')} />}
            {tab === 'safety' && <Safety scans={scans} onOpen={setOpen} notify={setToast} />}
            {tab === 'fleet' && <Fleet />}
            {tab === 'settings' && <Settings user={user} prefs={prefs} notify={setToast} onSignOut={onSignOut}
              onSave={(u) => { onUser(u); setClinic(u.clinic) }} onPrefs={(p) => { store.set('prefs', p); setPrefs(p) }} />}
          </div>
        </main>
      </div>
      {importing && <ImportModal onClose={() => setImporting(false)} onImport={addImported} operator={user.name} />}
      {openScan && (
        <Detail key={openScan.id} scan={openScan} clinic={clinic} onClose={() => setOpen(null)} update={(p) => update(openScan.id, p)}
          nav={navList} onNav={setOpen} notify={setToast} prefs={prefs} />
      )}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-5 z-[60] flex justify-center px-4">
        {toast && (
          <div className="flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm text-white shadow-lg">
            <CircleCheck className="size-4 text-teal-400" aria-hidden /> {toast}
          </div>
        )}
      </div>
    </div>
  )
}

function NavItem({ t, active, onClick, compact }: { t: (typeof TABS)[number]; active: boolean; onClick: () => void; compact?: boolean }) {
  const Icon = t.icon
  return (
    <button onClick={onClick} aria-current={active ? 'page' : undefined}
      className={`flex shrink-0 items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm ${compact ? 'whitespace-nowrap' : ''} ${active ? 'bg-white font-medium text-slate-900 shadow-sm ring-1 ring-slate-200' : 'text-slate-600 hover:bg-slate-100'}`}>
      <Icon className={`size-4 ${active ? 'text-teal-600' : 'text-slate-400'}`} aria-hidden />
      {t.label}
    </button>
  )
}

function Header({ clinic, setClinic, user, onSettings, onSignOut }: { clinic: string; setClinic: (c: string) => void; user: User; onSettings: () => void; onSignOut: () => void }) {
  const [menu, setMenu] = useState(false)
  const [me, setMe] = useState(false)
  return (
    <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-slate-200 bg-white px-4 py-2.5">
      <div className="flex items-center gap-2 pr-2">
        <img src="./icon.svg" alt="" className="size-7" />
        <span className="text-sm font-semibold tracking-wide">AETHERIS</span>
      </div>
      <div className="relative">
        <button onClick={() => setMenu(!menu)} aria-expanded={menu} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium hover:bg-slate-50">
          {clinic} <ChevronDown className="size-4 text-slate-400" />
        </button>
        {menu && (
          <div className="absolute left-0 z-40 mt-1 w-72 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
            {CLINICS.map((c) => (
              <button key={c} onClick={() => { setClinic(c); setMenu(false) }} className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-sm hover:bg-slate-50">
                {c} {c === clinic && <Check className="size-4 text-teal-600" />}
              </button>
            ))}
            <p className="border-t border-slate-100 px-3 py-2 text-xs text-slate-500">Demo: every clinic shows the same mock data.</p>
          </div>
        )}
      </div>
      <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-600">
        <span className="size-2 rounded-full bg-green-600" aria-hidden />
        Pi-Scanner #01 • Online • Last Sync 2m ago
      </span>
      <div className="relative ml-auto">
        <button onClick={() => setMe(!me)} aria-expanded={me} aria-label="Account menu" className="flex items-center gap-2 rounded-lg px-1.5 py-1 text-sm hover:bg-slate-50">
          <span className="hidden text-slate-500 sm:inline">{user.name}</span>
          <span className="grid size-8 place-items-center rounded-full bg-slate-200 text-xs font-semibold text-slate-700">{initials(user.name)}</span>
        </button>
        {me && (
          <div className="absolute right-0 z-40 mt-1 w-60 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
            <div className="border-b border-slate-100 px-3 py-2 text-xs text-slate-500"><div className="truncate font-medium text-slate-900">{user.name}</div><div className="truncate">{user.email}</div></div>
            <button onClick={() => { onSettings(); setMe(false) }} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-slate-50"><Gear className="size-4 text-slate-400" /> Settings</button>
            <button onClick={onSignOut} className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-slate-50"><LogOut className="size-4 text-slate-400" /> Sign out</button>
          </div>
        )}
      </div>
    </header>
  )
}

function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="relative block w-full sm:w-72">
      <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" aria-hidden />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className="w-full rounded-lg border border-slate-200 bg-white py-2 pr-3 pl-9 text-sm outline-none placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15" />
    </label>
  )
}

const matches = (s: Scan, q: string) => !q || (s.name + ' ' + s.mrn).toLowerCase().includes(q.trim().toLowerCase())

type Filter = 'all' | Result | 'export'
function Queue({ scans, onOpen, onImport }: { scans: Scan[]; onOpen: (id: string) => void; onImport: () => void }) {
  const [q, setQ] = useState('')
  const [f, setF] = useState<Filter>('all')
  const refer = scans.filter((s) => overall(s) === 'refer').length
  const pending = scans.filter((s) => s.ehr === 'pending').length
  const chips: [Filter, string, number][] = [
    ['all', 'All', scans.length],
    ...(['refer', 'unsure', 'retake', 'clear'] as Result[]).map((r): [Filter, string, number] => [r, RESULT_TEXT[r].short, scans.filter((s) => overall(s) === r).length]),
    ['export', 'Needs review / export', scans.filter((s) => s.ehr !== 'exported').length],
  ]
  const [sort, setSort] = useState<'priority' | 'time' | 'name'>('priority')
  const rows = scans
    .filter((s) => matches(s, q) && (f === 'all' || (f === 'export' ? s.ehr !== 'exported' : overall(s) === f)))
    .sort((a, b) => sort === 'name' ? a.name.localeCompare(b.name)
      : sort === 'time' ? +b.time - +a.time
      : PRIORITY[overall(a)] - PRIORITY[overall(b)] || +b.time - +a.time)
  const SortTh = ({ k, children }: { k: typeof sort; children: ReactNode }) => (
    <th className={th} aria-sort={sort === k ? (k === 'name' ? 'ascending' : 'descending') : undefined}>
      <button onClick={() => setSort(k)} className={`inline-flex items-center gap-1 hover:text-slate-900 ${sort === k ? 'text-slate-900' : ''}`}>
        {children} <ArrowUpDown className={`size-3 ${sort === k ? 'text-teal-600' : 'text-slate-300'}`} aria-hidden />
      </button>
    </th>
  )

  return (
    <>
      <PageTitle title="Today's scan queue" sub={new Date().toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })}>
        <div className="flex flex-wrap gap-2">
          <ExportMenu items={exportItems(scans, 'scan_queue')} />
          <button className={btn.primary} onClick={onImport}><ImagePlus className="size-4" /> Import photos</button>
        </div>
      </PageTitle>
      <div className={`${strip} lg:grid-cols-4`}>
        <Kpi label="Scans today" value={String(scans.length)} />
        <Kpi label="Referable DR detected" value={String(refer)} note={`${Math.round((refer / scans.length) * 100)}%`} />
        <Kpi label="Pending EHR export" value={String(pending)} />
        <Kpi label="Est. CPT 92229 revenue (month)" value={`$${(MONTH_BILLABLE * BILL_RATE).toLocaleString()}`} note={`${MONTH_BILLABLE} billable scans`} />
      </div>
      <Activity scans={scans} />
      <div className={card}>
        <div className="flex flex-col gap-3 border-b border-slate-200 p-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by result">
            {chips.map(([id, label, n]) => (
              <button key={id} onClick={() => setF(id)} aria-pressed={f === id}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${f === id ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
                {label} <span className={f === id ? 'text-slate-300' : 'text-slate-400'}>{n}</span>
              </button>
            ))}
          </div>
          <SearchBox value={q} onChange={setQ} placeholder="Search name or MRN" />
        </div>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/60">
              <tr><SortTh k="name">Patient</SortTh><th className={th}>DOB / Age</th><SortTh k="time">Scanned</SortTh><th className={th}>OD (right)</th><th className={th}>OS (left)</th><SortTh k="priority">AI result</SortTh><th className={th}>EHR</th><th className={th}><span className="sr-only">Action</span></th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((s) => (
                <tr key={s.id} onClick={() => onOpen(s.id)} onKeyDown={(e) => e.key === 'Enter' && onOpen(s.id)} tabIndex={0}
                  className={`cursor-pointer outline-none hover:bg-slate-50 focus-visible:bg-teal-50/60 ${s.ehr === 'exported' ? 'text-slate-500' : ''}`}>
                  <td className={td}><div className="font-medium text-slate-900">{s.name}</div><div className="text-xs text-slate-500">{s.mrn}</div></td>
                  <td className={td}><div>{fmtDate(new Date(s.dob + 'T00:00:00'))}</div><div className="text-xs text-slate-500">{age(s.dob)} y · {s.sex}</div></td>
                  <td className={`${td} text-slate-600`}>{fmtTime(s.time)}</td>
                  <td className={td}><EyeCell result={s.od.result} /></td>
                  <td className={td}><EyeCell result={s.os.result} /></td>
                  <td className={td}><Badge result={overall(s)} />{s.flagged && <div className="mt-1 text-xs text-amber-700">Retake flagged</div>}{eyesDisagree(s) && <div className="mt-1 text-xs text-amber-700">Eyes disagree</div>}</td>
                  <td className={td}><EhrStatus ehr={s.ehr} /></td>
                  <td className={`${td} text-right`}>
                    <button className={(s.ehr === 'exported' ? btn.secondary : btn.primary) + ' py-1.5'} onClick={(e) => { e.stopPropagation(); onOpen(s.id) }}>
                      {s.ehr === 'exported' ? 'View' : 'Review & Export'}
                    </button>
                  </td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-slate-500">No scans match.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}

// Scans per hour today, stacked by answer: shows the clinic's rhythm and when positives came in.
function Activity({ scans }: { scans: Scan[] }) {
  const hours = Array.from({ length: 9 }, (_, i) => 8 + i)
  const order: Result[] = ['refer', 'unsure', 'retake', 'clear']
  const color = { refer: 'bg-red-600', unsure: 'bg-amber-500', retake: 'bg-amber-300', clear: 'bg-teal-600/70' }
  const max = Math.max(...hours.map((h) => scans.filter((s) => s.time.getHours() === h).length), 1)
  return (
    <div className={`${card} mb-5 flex flex-col gap-3 p-4 sm:flex-row sm:items-end`}>
      <div className="shrink-0 sm:w-44">
        <div className="text-xs font-medium text-slate-500">Scans by hour</div>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500">
          {order.map((r) => <span key={r} className="inline-flex items-center gap-1.5"><span className={`size-2 rounded-sm ${color[r]}`} />{RESULT_TEXT[r].short}</span>)}
        </div>
      </div>
      <div className="grid flex-1 grid-cols-9 items-end gap-2">
        {hours.map((h) => {
          const at = scans.filter((s) => s.time.getHours() === h)
          return (
            <div key={h} className="flex flex-col items-center gap-1" title={`${at.length} scans`}>
              <div className="flex h-12 w-full max-w-10 flex-col-reverse overflow-hidden rounded-sm bg-slate-100">
                {order.slice().reverse().map((r) => {
                  const n = at.filter((s) => overall(s) === r).length
                  return n ? <div key={r} className={`${color[r]} border-t border-white`} style={{ height: `${(n / max) * 100}%` }} /> : null
                })}
              </div>
              <span className="text-[11px] text-slate-400">{h > 12 ? h - 12 : h}{h >= 12 ? 'p' : 'a'}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function EyeCell({ result }: { result: Result }) {
  const c = { clear: 'text-green-700', refer: 'text-red-700', unsure: 'text-amber-700', retake: 'text-amber-700' }[result]
  const word = { clear: 'No DR', refer: 'Referable', unsure: 'Unsure', retake: 'Ungradable' }[result]
  return <span className={`text-sm ${c}`}>{word}</span>
}

function ArchiveView({ scans, onOpen }: { scans: Scan[]; onOpen: (id: string) => void }) {
  const [q, setQ] = useState('')
  const rows = scans.filter((s) => matches(s, q)).sort((a, b) => +b.time - +a.time)
  return (
    <>
      <PageTitle title="Patient archive" sub={`${scans.length} scans on file`}>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          <SearchBox value={q} onChange={setQ} placeholder="Search name or MRN" />
          <ExportMenu items={exportItems(rows, 'patient_archive')} />
        </div>
      </PageTitle>
      <div className={`${card} relative overflow-x-auto`}>
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50/60">
            <tr><th className={th}>Date</th><th className={th}>Patient</th><th className={th}>Age</th><th className={th}>AI result</th><th className={th}>Referral</th><th className={th}>Device</th><th className={th}><span className="sr-only">Open</span></th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((s) => (
              <tr key={s.id} onClick={() => onOpen(s.id)} className="cursor-pointer hover:bg-slate-50">
                <td className={`${td} text-slate-600`}>{fmtDate(s.time)}</td>
                <td className={td}><div className="font-medium">{s.name}</div><div className="text-xs text-slate-500">{s.mrn}</div></td>
                <td className={td}>{age(s.dob)}</td>
                <td className={td}><Badge result={overall(s)} /></td>
                <td className={td}><RefStatus r={s.referral} /></td>
                <td className={`${td} text-slate-600`}>{s.device}</td>
                <td className={`${td} text-right text-slate-400`}><ChevronRight className="inline size-4" /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

const REF_TEXT: Record<Referral, string> = { none: 'Not sent', sent: 'Sent', viewed: 'Viewed by specialist', booked: 'Appointment booked', seen: 'Seen' }
function RefStatus({ r }: { r: Referral }) {
  return <span className={`text-sm ${r === 'none' ? 'text-slate-400' : r === 'seen' ? 'text-green-700' : 'text-slate-700'}`}>{REF_TEXT[r]}</span>
}

function Referrals({ scans, onOpen, update, notify, clinic }: { scans: Scan[]; onOpen: (id: string) => void; update: (id: string, p: Partial<Scan>) => void; notify: (m: string) => void; clinic: string }) {
  const [texting, setTexting] = useState(false)
  const [f, setF] = useState<'open' | 'overdue' | 'seen' | 'all'>('open')
  const [logging, setLogging] = useState<Scan | null>(null)
  const all = scans.filter((s) => s.referral !== 'none' || DUE_DAYS[overall(s)] !== undefined)
  const late = (s: Scan) => daysLate(s) ?? -Infinity
  const open = all.filter((s) => s.referral !== 'seen')
  const overdue = open.filter((s) => late(s) > 0)
  const rows = (f === 'open' ? open : f === 'overdue' ? overdue : f === 'seen' ? all.filter((s) => s.referral === 'seen') : all)
    .sort((a, b) => late(b) - late(a) || +b.time - +a.time) // most overdue first
  const closed = all.length - open.length
  const callList = () => {
    downloadCsv(`overdue_referrals_${new Date().toISOString().slice(0, 10)}_DEMO.csv`, [['patient', 'mrn', 'dob', 'scanned', 'ai_result', 'status', 'due', 'days_overdue', 'last_contact'],
      ...overdue.map((s) => [s.name, s.mrn, s.dob, s.time.toISOString().slice(0, 10), overall(s), REF_TEXT[s.referral], due(s)!.toISOString().slice(0, 10), late(s), s.contacts?.at(-1)?.what ?? ''])])
    notify(`Call list exported (${overdue.length} patients)`)
  }
  return (
    <>
      <PageTitle title="Referrals & follow-up" sub="Every refer, unsure and ungradable scan until the patient is seen by eye care">
        <div className="flex flex-wrap gap-2">
          <button className={btn.secondary} onClick={() => setTexting(true)} disabled={!overdue.length}><MessageSquareText className="size-4" /> Text overdue patients</button>
          <button className={btn.secondary} onClick={callList} disabled={!overdue.length}><Download className="size-4" /> Export call list</button>
        </div>
      </PageTitle>
      <div className={`${strip} sm:grid-cols-4`}>
        <Kpi label="Open (not yet seen)" value={String(open.length)} />
        <Kpi label="Overdue" value={String(overdue.length)} note={overdue.length ? 'call these first' : undefined} />
        <Kpi label="Referral not sent yet" value={String(open.filter((s) => s.referral === 'none').length)} />
        <Kpi label="Loop closed (seen)" value={`${all.length ? Math.round((closed / all.length) * 100) : 0}%`} note={`${closed} of ${all.length}`} />
      </div>
      <div className={card}>
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 p-3" role="group" aria-label="Filter referrals">
          {([['open', 'Open', open.length], ['overdue', 'Overdue', overdue.length], ['seen', 'Seen', closed], ['all', 'All', all.length]] as const).map(([id, label, n]) => (
            <button key={id} onClick={() => setF(id)} aria-pressed={f === id}
              className={`rounded-md px-2.5 py-1 text-xs font-medium ${f === id ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
              {label} <span className={f === id ? 'text-slate-300' : 'text-slate-400'}>{n}</span>
            </button>
          ))}
        </div>
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/60">
              <tr><th className={th}>Scanned</th><th className={th}>Patient</th><th className={th}>AI result</th><th className={th}>Finding</th><th className={th}>Status / last contact</th><th className={th}>Due</th><th className={th}><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((s) => {
                const worst = s.od.result === overall(s) ? s.od : s.os
                const d = due(s), n = late(s), last = s.contacts?.at(-1)
                return (
                  <tr key={s.id} onClick={() => onOpen(s.id)} className="cursor-pointer hover:bg-slate-50">
                    <td className={`${td} text-slate-600`}>{fmtDate(s.time)}</td>
                    <td className={td}><div className="font-medium">{s.name}</div><div className="text-xs text-slate-500">{s.mrn}</div></td>
                    <td className={td}><Badge result={overall(s)} /></td>
                    <td className={`${td} min-w-44 whitespace-normal text-slate-600`}>{worst.finding} ({worst === s.od ? 'OD' : 'OS'})</td>
                    <td className={td}><RefStatus r={s.referral} />{last && <div className="text-xs text-slate-500">{last.what} · {fmtDate(last.at)}</div>}</td>
                    <td className={td}>
                      {d ? <><div>{fmtDate(d)}</div><div className={`text-xs ${n > 0 ? 'font-medium text-red-700' : 'text-slate-500'}`}>{n > 0 ? `${n} d overdue` : `in ${-n} d`}</div></> : <span className="text-green-700">Closed</span>}
                    </td>
                    <td className={`${td} text-right`}>
                      {/* One next step per row: send the referral first, then chase it until the patient is seen. */}
                      {s.referral === 'none' ? <button className={btn.primary + ' py-1.5'} onClick={(e) => { e.stopPropagation(); onOpen(s.id) }}>Review & refer</button>
                        : s.referral !== 'seen' && <button className={btn.secondary + ' py-1.5'} onClick={(e) => { e.stopPropagation(); setLogging(s) }}><Phone className="size-4" /> Log contact</button>}
                    </td>
                  </tr>
                )
              })}
              {!rows.length && <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-500">Nothing here.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
      {texting && <TextModal names={overdue.map((s) => s.name)} onClose={() => setTexting(false)}
        message={(first) => `Hi ${first}, this is ${clinic}. Your eye photos showed you need to see an eye doctor. Please call us at (303) 555-0100 to book. Reply STOP to opt out.`}
        onQueue={() => {
          for (const s of overdue) update(s.id, { contacts: [...(s.contacts ?? []), { at: new Date(), what: 'Text reminder (demo, not sent)' }] })
          notify(`${overdue.length} text reminders logged (demo: nothing was sent)`); setTexting(false)
        }} />}
      {logging && <ContactModal scan={logging} onClose={() => setLogging(null)} onSave={(what, referral) => {
        update(logging.id, { contacts: [...(logging.contacts ?? []), { at: new Date(), what }], ...(referral && { referral }) })
        notify(`Logged for ${logging.name}: ${what}`); setLogging(null)
      }} />}
    </>
  )
}

// Follow-up outcomes; the last two also move the referral forward.
const OUTCOMES: [string, Referral?][] = [['Called, no answer'], ['Left voicemail'], ['Letter mailed'], ['Patient declined'],
  ['Appointment booked', 'booked'], ['Seen by eye care (report received)', 'seen']]
function ContactModal({ scan, onClose, onSave }: { scan: Scan; onClose: () => void; onSave: (what: string, r?: Referral) => void }) {
  const [note, setNote] = useState('')
  return (
    <Modal title={`Log follow-up: ${scan.name}`} onClose={onClose}>
      <div className="space-y-3 p-5">
        <ol className="space-y-1 text-xs text-slate-500">
          {(scan.contacts ?? []).map((c, i) => <li key={i}>{fmtDate(c.at)}: {c.what}</li>)}
          {!scan.contacts?.length && <li>No contact logged yet.</li>}
        </ol>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" aria-label="Note"
          className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15" />
        <div className="grid grid-cols-2 gap-2">
          {OUTCOMES.map(([what, r]) => (
            <button key={what} className={(r ? btn.primary : btn.secondary) + ' py-2 text-left'} onClick={() => onSave(note.trim() ? `${what}: ${note.trim()}` : what, r)}>{what}</button>
          ))}
        </div>
      </div>
    </Modal>
  )
}

function Billing({ today, notify, onGaps }: { today: Scan[]; notify: (m: string) => void; onGaps: () => void }) {
  const rows = useMemo(() => billingRows(today), [today])
  const pct = Math.round((HEDIS.screened / HEDIS.registry) * 100)
  const waiting = today.filter((s) => billable(s) && !s.signed && s.ehr === 'review').length
  const month = new Date().toLocaleDateString([], { month: 'long', year: 'numeric' })
  function csv() {
    downloadCsv(`cpt92229_batch_${new Date().toISOString().slice(0, 7)}_DEMO.csv`, [['date', 'patient', 'mrn', 'cpt', 'ai_result', 'amount_usd'],
      ...rows.map((r) => [r.date.toISOString().slice(0, 10), r.name, r.mrn, '92229', r.result, BILL_RATE])])
    notify(`CSV batch exported (${rows.length} scans)`)
  }
  return (
    <>
      <PageTitle title="Revenue & HEDIS" sub={`CPT 92229 batch for ${month}`}>
        <div className="flex gap-2">
          <button className={btn.secondary} onClick={csv}><Download className="size-4" /> Export CSV</button>
          <button className={btn.secondary} onClick={() => print()}><Printer className="size-4" /> Export PDF</button>
        </div>
      </PageTitle>
      {/* Revenue view: what was billed, what is waiting, what can never be billed, and the quality score, in one strip. */}
      <div className={`${strip} lg:grid-cols-4`}>
        <Kpi label="Billed this month (CPT 92229)" value={`$${(MONTH_BILLABLE * BILL_RATE).toLocaleString()}`} note={`${MONTH_BILLABLE} scans`} />
        <Kpi label="Waiting for sign-off" value={`$${(waiting * BILL_RATE).toLocaleString()}`} note={`${waiting} scans today: sign to bill`} />
        <Kpi label="Not billable today" value={String(today.length - today.filter(billable).length)} note="ungradable or imported" />
        <Kpi label="HEDIS eye exam" value={`${pct}%`} note={`${toGoal()} more to reach 80%`} />
      </div>
      <div className="mb-5 grid gap-4 lg:grid-cols-3">
        <div className={`${card} p-4 lg:col-span-2`}>
          <div className="flex items-baseline justify-between">
            <h2 className="text-sm font-semibold">Annual diabetic eye screening (HEDIS EED)</h2>
            <span className="text-sm text-slate-500">Goal 80%</span>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-semibold tracking-tight">{pct}%</span>
            <span className="text-sm text-slate-500">of {HEDIS.registry} diabetic patients screened ({HEDIS.screened})</span>
          </div>
          <div className="relative mt-3 h-2.5 rounded-full bg-slate-100" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Screening compliance">
            <div className="h-full rounded-full bg-teal-600" style={{ width: pct + '%' }} />
            <div className="absolute top-[-3px] h-4 w-px bg-slate-400" style={{ left: '80%' }} title="Goal" />
          </div>
          <p className="mt-3 text-xs text-slate-500">{HEDIS.registry - HEDIS.screened} patients still have an open care gap this year. <button onClick={onGaps} className="font-medium text-teal-700 hover:underline">See who</button></p>
        </div>
        <div className={`${card} p-4`}>
          <h2 className="text-sm font-semibold">This month</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Billable scans</dt><dd className="font-medium">{MONTH_BILLABLE}</dd></div>
            <div className="flex justify-between"><dt className="text-slate-500">Rate (mock)</dt><dd className="font-medium">${BILL_RATE} / scan</dd></div>
            <div className="flex justify-between border-t border-slate-100 pt-2"><dt className="text-slate-500">Est. revenue</dt><dd className="font-semibold">${(MONTH_BILLABLE * BILL_RATE).toLocaleString()}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-slate-500">Ungradable scans are not billed.</p>
        </div>
      </div>
      <div className={`${card} relative overflow-x-auto`} data-print>
        <div className="hidden px-4 pt-4 text-sm font-semibold print:block">CPT 92229 batch, {month} · DEMO, mock data</div>
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50/60">
            <tr><th className={th}>Date</th><th className={th}>Patient</th><th className={th}>MRN</th><th className={th}>CPT</th><th className={th}>AI result</th><th className={`${th} text-right`}>Amount</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r, i) => (
              <tr key={i}>
                <td className={`${td} text-slate-600`}>{fmtDate(r.date)}</td>
                <td className={`${td} font-medium`}>{r.name}</td>
                <td className={`${td} text-slate-600`}>{r.mrn}</td>
                <td className={td}>92229</td>
                <td className={td}><Badge result={r.result} /></td>
                <td className={`${td} text-right`}>${BILL_RATE}.00</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

// Text reminders: preview the message, then log it on each patient. Demo: nothing is sent (needs a backend and a HIPAA-signed SMS vendor).
function TextModal({ names, message, onQueue, onClose }: { names: string[]; message: (first: string) => string; onQueue: () => void; onClose: () => void }) {
  return (
    <Modal title={`Text ${names.length} patient${names.length === 1 ? '' : 's'}`} onClose={onClose}>
      <div className="space-y-3 p-5 text-sm">
        <div className="rounded-2xl rounded-bl-sm bg-slate-100 p-3">{message(names[0]?.split(' ')[0] ?? '')}</div>
        <p className="text-xs text-slate-500">Each patient gets their own first name. To: {names.slice(0, 4).join(', ')}{names.length > 4 && ` and ${names.length - 4} more`}.</p>
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">Demo: no text is sent. A real version needs a server and an SMS service that signs a HIPAA agreement.</p>
        <button className={btn.primary + ' w-full'} onClick={onQueue}><MessageSquareText className="size-4" /> Log reminders (demo)</button>
      </div>
    </Modal>
  )
}

// Care gaps: diabetic patients with no eye exam this year, those with a primary care visit booked first (screen them then).
function CareGaps({ notify, clinic }: { notify: (m: string) => void; clinic: string }) {
  const [texted, setTexted] = useState<Set<string>>(new Set())
  const [texting, setTexting] = useState(false)
  const [q, setQ] = useState('')
  const rows = CARE_GAPS.filter((g) => !q || (g.name + ' ' + g.mrn).toLowerCase().includes(q.trim().toLowerCase()))
    .sort((a, b) => (a.visit ? +a.visit : Infinity) - (b.visit ? +b.visit : Infinity) || (a.lastEye ? +a.lastEye : 0) - (b.lastEye ? +b.lastEye : 0))
  const todo = rows.filter((g) => !g.visit && !texted.has(g.mrn))
  const csv = () => {
    downloadCsv(`care_gaps_${new Date().toISOString().slice(0, 10)}_DEMO.csv`, [['patient', 'mrn', 'dob', 'phone', 'last_eye_exam', 'next_visit'],
      ...rows.map((g) => [g.name, g.mrn, g.dob, g.phone, g.lastEye?.toISOString().slice(0, 10) ?? 'never', g.visit?.toISOString().slice(0, 10) ?? ''])])
    notify(`Care-gap list exported (${rows.length} patients)`)
  }
  const last = (g: Gap) => (g.lastEye ? fmtDate(g.lastEye) : <span className="text-red-700">Never</span>)
  return (
    <>
      <PageTitle title="Care gaps" sub="Diabetic patients on the registry with no eye exam this year">
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          <SearchBox value={q} onChange={setQ} placeholder="Search name or MRN" />
          <button className={btn.secondary} onClick={() => setTexting(true)} disabled={!todo.length}><MessageSquareText className="size-4" /> Text the rest</button>
          <button className={btn.secondary} onClick={csv}><Download className="size-4" /> Export list</button>
        </div>
      </PageTitle>
      <div className={`${strip} lg:grid-cols-4`}>
        <Kpi label="Open care gaps" value={String(CARE_GAPS.length)} note={`of ${HEDIS.registry} on the registry`} />
        <Kpi label="Visit booked in 30 days" value={String(CARE_GAPS.filter((g) => g.visit).length)} note="scan them at that visit" />
        <Kpi label="Never had an eye exam" value={String(CARE_GAPS.filter((g) => !g.lastEye).length)} />
        <Kpi label="Needed to reach 80%" value={String(toGoal())} note={`now ${Math.round((HEDIS.screened / HEDIS.registry) * 100)}%`} />
      </div>
      <div className={`${card} relative overflow-x-auto`}>
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50/60">
            <tr><th className={th}>Patient</th><th className={th}>Age</th><th className={th}>Last eye exam</th><th className={th}>Next primary care visit</th><th className={th}>Phone</th><th className={th}>Outreach</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((g) => (
              <tr key={g.mrn}>
                <td className={td}><div className="font-medium">{g.name}</div><div className="text-xs text-slate-500">{g.mrn}</div></td>
                <td className={td}>{age(g.dob)}</td>
                <td className={td}>{last(g)}</td>
                <td className={td}>{g.visit ? <span className="font-medium text-teal-700">{fmtDate(g.visit)} · scan then</span> : <span className="text-slate-400">None booked</span>}</td>
                <td className={`${td} text-slate-600`}>{g.phone}</td>
                <td className={`${td} text-slate-600`}>{texted.has(g.mrn) ? 'Texted (demo)' : g.visit ? 'Flag on the visit' : 'Not contacted'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {texting && <TextModal names={todo.map((g) => g.name)} onClose={() => setTexting(false)}
        message={(first) => `Hi ${first}, this is ${clinic}. Your yearly diabetic eye check is due. It takes 5 minutes, no eye drops. Call (303) 555-0100 to book. Reply STOP to opt out.`}
        onQueue={() => { setTexted(new Set([...texted, ...todo.map((g) => g.mrn)])); notify(`${todo.length} text reminders logged (demo: nothing was sent)`); setTexting(false) }} />}
    </>
  )
}

function Fleet() {
  const S = {
    online: ['Online', 'bg-green-600', Wifi],
    charging: ['Charging', 'bg-amber-500', BatteryCharging],
    offline: ['Offline', 'bg-slate-400', WifiOff],
  } as const
  return (
    <>
      <PageTitle title="Device fleet" sub="Handheld scanners registered to this clinic" />
      <p className={`${card} mb-4 p-4 text-sm text-slate-600`}>
        <strong className="font-semibold text-slate-900">Clinic self-calibration (research preview).</strong> A new camera shifts the AI's scores.
        Each scanner re-measures its internal statistics on {CALIB_MIN} of the clinic's own photos, with no grades needed (AdaBN).
        In this project's test on another clinic's camera (IDRiD), it raised the share of healthy eyes cleared from 40% to 75% while
        still catching 96% of sick eyes. Not yet tested on Aetheris photos.
      </p>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {DEVICES.map((d) => {
          const [label, dot, Icon] = S[d.status]
          return (
            <div key={d.id} className={`${card} p-4`}>
              <div className="flex items-start justify-between">
                <div>
                  <div className="font-semibold">{d.id}</div>
                  <div className="text-sm text-slate-500">{d.room}</div>
                </div>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 px-2.5 py-0.5 text-xs text-slate-600">
                  <span className={`size-2 rounded-full ${dot}`} /> {label}
                </span>
              </div>
              <dl className="mt-4 grid grid-cols-2 gap-y-2 text-sm">
                <dt className="text-slate-500">Last sync</dt><dd>{d.sync}</dd>
                <dt className="text-slate-500">Scans today</dt><dd>{d.scansToday}</dd>
                <dt className="text-slate-500">Scans this month</dt><dd>{d.scansMonth}</dd>
                <dt className="text-slate-500">AI model</dt><dd>{d.model}</dd>
                <dt className="text-slate-500">Software</dt><dd>{d.software}{d.software !== 'v0.4.2' && <span className="ml-1 text-amber-700">· update</span>}</dd>
                <dt className="text-slate-500">Storage used</dt><dd>{d.storage}%</dd>
              </dl>
              <div className="mt-4 border-t border-slate-100 pt-3 text-sm">
                <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                  <span>Clinic self-calibration</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] tracking-wide uppercase">Research preview</span>
                </div>
                {d.calib.on
                  ? <p className="mt-1 text-green-700">Calibrated to this clinic on {d.calib.on} from {d.calib.photos} ungraded photos</p>
                  : <>
                    <div className="mt-1.5 h-1.5 rounded-full bg-slate-100" role="progressbar" aria-valuenow={d.calib.photos} aria-valuemin={0} aria-valuemax={CALIB_MIN} aria-label="Set-up photos collected">
                      <div className="h-full rounded-full bg-teal-600" style={{ width: `${Math.min(100, (d.calib.photos / CALIB_MIN) * 100)}%` }} />
                    </div>
                    <p className="mt-1 text-slate-600">{d.calib.photos} of {CALIB_MIN} set-up photos. Uses the factory settings until then.</p>
                  </>}
              </div>
              <div className="mt-3 flex items-center gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                <Icon className="size-4" aria-hidden /> {d.status === 'offline' ? 'Not seen since last sync; check power and Wi-Fi' : 'Light-safety self-test passed in the last 24 h'}
              </div>
            </div>
          )
        })}
      </div>
    </>
  )
}

// The queue's and archive's Export menu: a spreadsheet for people, a FHIR file for the clinic's own EHR.
const exportItems = (scans: Scan[], name: string) => [
  { label: 'Spreadsheet (CSV)', hint: 'One row per scan, opens in Excel or Sheets', onClick: () => exportScans(scans, name) },
  { label: 'EHR file (FHIR)', hint: 'Imports into Epic, Oracle Health, athena', onClick: () => exportFhir(scans, name) },
]

// One row per scan, for the queue and archive "Export CSV" buttons (opens in Excel / Sheets).
function exportScans(scans: Scan[], name: string) {
  downloadCsv(`aetheris_${name}_${new Date().toISOString().slice(0, 10)}_DEMO.csv`, [
    ['scanned', 'patient', 'mrn', 'dob', 'sex', 'od_result', 'od_finding', 'os_result', 'os_finding', 'overall', 'ehr', 'referral', 'signed_by', 'device', 'source'],
    ...scans.map((s) => [s.time.toISOString(), s.name, s.mrn, s.dob, s.sex, s.od.result, s.od.finding, s.os.result, s.os.finding,
      overall(s), s.ehr, s.referral, s.signed?.by ?? '', s.device, s.imported ? 'imported' : 'scanner']),
  ])
}
