import { useState, type FormEvent, type ReactNode } from 'react'
import { LogIn, UserPlus, LogOut, RotateCcw, Eye, EyeOff } from 'lucide-react'
import { CLINICS, DEVICES } from './data.ts'
import { btn, card } from './ui.tsx'
import type { Mode } from './Retina.tsx'

// Demo accounts: kept in this browser's localStorage only. There is no server, so no real sign-in happens and
// no password is stored. shortcut: swap for a real auth backend (and server-side sessions) before any real data.
export type User = { name: string; email: string; role: string; clinic: string }
export type Prefs = { mode: Mode; heat: boolean }
export const DEFAULT_PREFS: Prefs = { mode: 'color', heat: false }
const ROLES = ['Registered nurse (RN)', 'Medical assistant (MA)', 'Physician (MD / DO)', 'Nurse practitioner (NP)', 'Optometrist (OD)', 'Clinic admin']

export const store = {
  get<T>(key: string, fallback: T): T {
    try { return JSON.parse(localStorage.getItem('aetheris.' + key) ?? 'null') ?? fallback } catch { return fallback }
  },
  set(key: string, v: unknown) { try { localStorage.setItem('aetheris.' + key, JSON.stringify(v)) } catch { /* private mode: keep in memory only */ } },
  clear() { try { Object.keys(localStorage).filter((k) => k.startsWith('aetheris.')).forEach((k) => localStorage.removeItem(k)) } catch { /* ignore */ } },
}

export const initials = (name: string) => name.replace(/^(Dr\.?|Mr\.?|Ms\.?|Mrs\.?)\s+/i, '').split(/[\s,]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('')
const validEmail = (e: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e.trim())

const input = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15 aria-[invalid=true]:border-red-500'
function Field({ label, error, children, hint }: { label: string; error?: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-slate-700">{label}</span>
      {children}
      {error ? <span className="mt-1 block text-xs text-red-600">{error}</span> : hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  )
}

function Password({ value, onChange, error, label = 'Password', autoComplete }: { value: string; onChange: (v: string) => void; error?: string; label?: string; autoComplete: string }) {
  const [show, setShow] = useState(false)
  return (
    <Field label={label} error={error} hint={autoComplete === 'new-password' && label === 'Password' ? 'At least 8 characters.' : undefined}>
      <span className="relative block">
        <input type={show ? 'text' : 'password'} value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete}
          aria-invalid={!!error} className={input + ' pr-10'} />
        <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'}
          className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-600">
          {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </span>
    </Field>
  )
}

export function AuthScreen({ onDone }: { onDone: (u: User) => void }) {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [f, setF] = useState({ name: '', email: '', role: ROLES[0], clinic: CLINICS[0], password: '', confirm: '', agree: false })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const set = (k: keyof typeof f) => (v: string | boolean) => setF({ ...f, [k]: v })
  const signup = mode === 'signup'

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const err: Record<string, string> = {}
    if (!validEmail(f.email)) err.email = 'Enter a valid email address.'
    if (signup) {
      if (!f.name.trim()) err.name = 'Enter your name.'
      if (f.password.length < 8) err.password = 'Use at least 8 characters.'
      if (f.confirm !== f.password) err.confirm = 'Passwords do not match.'
      if (!f.agree) err.agree = 'Please confirm you understand this is a demo.'
    } else if (!f.password) err.password = 'Enter your password.'
    setErrors(err)
    if (Object.keys(err).length) return
    // Demo: signing in reuses the profile saved at sign-up on this device, if the email matches.
    const saved = store.get<User | null>('profile', null)
    const email = f.email.trim().toLowerCase()
    onDone(signup ? { name: f.name.trim(), email, role: f.role, clinic: f.clinic }
      : saved?.email === email ? saved : { name: email.split('@')[0], email, role: ROLES[0], clinic: CLINICS[0] })
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <div className="border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-center text-xs text-amber-900">
        <strong className="font-semibold">Demo</strong> · no real accounts · nothing leaves this device · not for clinical use
      </div>
      <div className="flex flex-1 items-start justify-center px-4 py-10 sm:items-center">
        <div className="w-full max-w-sm">
          <div className="mb-6 flex items-center gap-2">
            <img src="./icon.svg" alt="" className="size-8" />
            <span className="text-sm font-semibold tracking-wide">AETHERIS</span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight">{signup ? 'Create your clinic account' : 'Sign in'}</h1>
          <p className="mt-1 text-sm text-slate-500">{signup ? 'Review scans from your Aetheris scanners.' : 'Welcome back. Sign in to review today’s scans.'}</p>

          <form onSubmit={submit} noValidate className={`${card} mt-6 space-y-4 p-5`}>
            {signup && <Field label="Full name" error={errors.name}><input value={f.name} onChange={(e) => set('name')(e.target.value)} autoComplete="name" aria-invalid={!!errors.name} className={input} placeholder="e.g. Karen Alvarez" /></Field>}
            <Field label="Work email" error={errors.email}><input type="email" value={f.email} onChange={(e) => set('email')(e.target.value)} autoComplete="email" aria-invalid={!!errors.email} className={input} placeholder="name@clinic.org" /></Field>
            {signup && (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Role"><select value={f.role} onChange={(e) => set('role')(e.target.value)} className={input}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></Field>
                <Field label="Clinic"><select value={f.clinic} onChange={(e) => set('clinic')(e.target.value)} className={input}>{CLINICS.map((c) => <option key={c}>{c}</option>)}</select></Field>
              </div>
            )}
            <Password value={f.password} onChange={set('password')} error={errors.password} autoComplete={signup ? 'new-password' : 'current-password'} />
            {signup && <Password label="Confirm password" value={f.confirm} onChange={set('confirm')} error={errors.confirm} autoComplete="new-password" />}
            {signup && (
              <label className="flex items-start gap-2 text-sm text-slate-600">
                <input type="checkbox" checked={f.agree} onChange={(e) => set('agree')(e.target.checked)} className="mt-0.5 size-4 accent-teal-600" />
                <span>I understand this is a demo with made-up patients, and Aetheris is not a cleared medical device.
                  {errors.agree && <span className="mt-1 block text-xs text-red-600">{errors.agree}</span>}</span>
              </label>
            )}
            <button type="submit" className={btn.primary + ' w-full'}>
              {signup ? <><UserPlus className="size-4" /> Create account</> : <><LogIn className="size-4" /> Sign in</>}
            </button>
            {!signup && <p className="text-center text-xs text-slate-500">Demo: any email and password work.</p>}
          </form>

          <p className="mt-5 text-center text-sm text-slate-600">
            {signup ? 'Already have an account?' : 'New to Aetheris?'}{' '}
            <button onClick={() => { setMode(signup ? 'login' : 'signup'); setErrors({}) }} className="font-medium text-teal-700 hover:underline">
              {signup ? 'Sign in' : 'Create an account'}
            </button>
          </p>
          <p className="mt-2 text-center">
            <button onClick={() => onDone({ name: 'K. Alvarez, RN', email: 'demo@aetheris.example', role: ROLES[0], clinic: CLINICS[0] })}
              className="text-xs text-slate-500 underline-offset-2 hover:underline">Skip: try the demo as K. Alvarez, RN</button>
          </p>
        </div>
      </div>
    </div>
  )
}

function Section({ title, sub, children }: { title: string; sub: string; children: ReactNode }) {
  return (
    <section className={`${card} grid gap-4 p-5 md:grid-cols-[14rem_1fr] md:gap-8`}>
      <div><h2 className="text-sm font-semibold">{title}</h2><p className="mt-1 text-xs text-slate-500">{sub}</p></div>
      <div className="space-y-4">{children}</div>
    </section>
  )
}

export function Settings({ user, prefs, onSave, onPrefs, onSignOut, notify }: {
  user: User; prefs: Prefs; onSave: (u: User) => void; onPrefs: (p: Prefs) => void; onSignOut: () => void; notify: (m: string) => void
}) {
  const [p, setP] = useState(user)
  const [err, setErr] = useState('')
  const dirty = JSON.stringify(p) !== JSON.stringify(user)
  const save = (e: FormEvent) => {
    e.preventDefault()
    if (!p.name.trim()) return setErr('Enter your name.')
    if (!validEmail(p.email)) return setErr('Enter a valid email address.')
    setErr(''); onSave({ ...p, name: p.name.trim(), email: p.email.trim().toLowerCase() }); notify('Profile saved')
  }
  const pref = (patch: Partial<Prefs>) => { onPrefs({ ...prefs, ...patch }); notify('Preference saved') }

  return (
    <div className="space-y-4">
      <div className="mb-5">
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-0.5 text-sm text-slate-500">Your profile, clinic and review preferences. Saved on this device only (demo).</p>
      </div>

      <form onSubmit={save}>
        <Section title="Profile" sub="Shown in the header and on reports you sign.">
          <div className="flex items-center gap-3">
            <span className="grid size-11 place-items-center rounded-full bg-slate-200 text-sm font-semibold text-slate-700">{initials(p.name) || '?'}</span>
            <div className="text-sm"><div className="font-medium">{p.name || 'Your name'}</div><div className="text-slate-500">{p.role}</div></div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Full name"><input value={p.name} onChange={(e) => setP({ ...p, name: e.target.value })} className={input} autoComplete="name" /></Field>
            <Field label="Work email"><input type="email" value={p.email} onChange={(e) => setP({ ...p, email: e.target.value })} className={input} autoComplete="email" /></Field>
            <Field label="Role"><select value={p.role} onChange={(e) => setP({ ...p, role: e.target.value })} className={input}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></Field>
            <Field label="Home clinic" hint="Opened when you sign in."><select value={p.clinic} onChange={(e) => setP({ ...p, clinic: e.target.value })} className={input}>{CLINICS.map((c) => <option key={c}>{c}</option>)}</select></Field>
          </div>
          {err && <p className="text-sm text-red-600">{err}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={!dirty} className={btn.primary}>Save profile</button>
            {dirty && <button type="button" onClick={() => { setP(user); setErr('') }} className={btn.secondary}>Cancel</button>}
          </div>
        </Section>
      </form>

      <Section title="Review workspace" sub="How each scan opens in the two-eye viewer.">
        <Field label="Default image view">
          <div className="inline-flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1" role="radiogroup" aria-label="Default image view">
            {([['color', 'Color'], ['redfree', 'Red-free'], ['nir', '850 nm NIR']] as [Mode, string][]).map(([m, l]) => (
              <button key={m} type="button" role="radio" aria-checked={prefs.mode === m} onClick={() => pref({ mode: m })}
                className={`rounded-md px-3 py-1.5 text-sm ${prefs.mode === m ? 'bg-white font-medium shadow-sm ring-1 ring-slate-200' : 'text-slate-600 hover:text-slate-900'}`}>{l}</button>
            ))}
          </div>
        </Field>
        <label className="flex items-center justify-between gap-4 text-sm">
          <span><span className="font-medium text-slate-700">Show heat map by default</span><span className="block text-xs text-slate-500">Where the model looked. A visual aid, not a lesion map.</span></span>
          <input type="checkbox" role="switch" checked={prefs.heat} onChange={(e) => pref({ heat: e.target.checked })} className="size-5 accent-teal-600" />
        </label>
      </Section>

      <Section title="Paired scanners" sub="Scanners that send scans to this clinic.">
        <ul className="divide-y divide-slate-100 text-sm">
          {DEVICES.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span><span className="font-medium">{d.id}</span> <span className="text-slate-500">· {d.room}</span></span>
              <span className="text-xs text-slate-500">{d.status} · synced {d.sync} · {d.software}</span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-slate-500">Pairing a new scanner is not available in the demo.</p>
      </Section>

      <Section title="Account" sub="Signed in as this demo user.">
        <div className="text-sm text-slate-600">{user.email}</div>
        <div className="flex flex-wrap gap-2">
          <button onClick={onSignOut} className={btn.secondary}><LogOut className="size-4" /> Sign out</button>
          <button onClick={() => { store.clear(); location.reload() }} className={btn.secondary + ' text-red-700'}><RotateCcw className="size-4" /> Reset demo (clear this device)</button>
        </div>
      </Section>
    </div>
  )
}
