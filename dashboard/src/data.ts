// Mock data only: made-up patients, no real photos (retinas are drawn in code, see Retina.tsx).
// Answers use the Aetheris device's own words (rig/pi_screen.py answers.csv): clear / refer / unsure / retake.

export type Result = 'clear' | 'refer' | 'unsure' | 'retake'
export type Ehr = 'exported' | 'pending' | 'review'
export type Referral = 'none' | 'sent' | 'viewed' | 'booked' | 'seen'

export interface Eye {
  result: Result
  finding: string // short text shown under the eye and in the report
  gradability: number // 0-100, the quality gate's score
  seed: number // draws this eye's vessels and lesions
  lesions: number // 0 = none drawn
  haze?: boolean // media opacity (cataract) or small pupil: picture washed out
  reason?: RetakeReason // why an ungradable eye could not be read
  image?: string // an imported photo (data URL), shown instead of the drawn retina
}

export interface Scan {
  id: string
  name: string
  mrn: string
  dob: string // YYYY-MM-DD
  sex: 'F' | 'M'
  time: Date
  od: Eye // right eye
  os: Eye // left eye
  ehr: Ehr
  referral: Referral
  operator: string
  device: string
  flagged?: boolean // clinician asked for a retake; the scanner prompts on its next sync
  signed?: { by: string; at: Date } // clinician review signed (moves 'review' to 'pending' export)
  imported?: boolean // photos added by hand, not screened by a scanner (no AI answer, not billed)
  overread?: Result // the clinician's own answer at sign-off; differs from overall() = a disagreement with the AI
  contacts?: { at: Date; what: string }[] // follow-up calls / letters for this referral, oldest first
}

// Why a photo could not be read, and what to do next (real programs lose 20-30% of patients here).
export type RetakeReason = 'small_pupil' | 'cataract' | 'blur' | 'glare'
export const RETAKE_FIX: Record<RetakeReason, { label: string; next: string }> = {
  small_pupil: { label: 'Small pupil / too dark', next: 'Dim the room and wait 2 minutes, or dilate per clinic protocol, then retake.' },
  cataract: { label: 'Cloudy lens (cataract likely)', next: 'A retake rarely helps. Refer to eye care for a dilated exam.' },
  blur: { label: 'Blurry / out of focus', next: 'Wipe the lens, refocus, ask the patient to hold still, then retake.' },
  glare: { label: 'Glare / reflection', next: 'Re-aim at the centre of the pupil and seal the eyecup, then retake.' },
}

// Days until the eye-care visit is due, by answer (mock program policy). A 'seen' referral closes the loop.
export const DUE_DAYS: Partial<Record<Result, number>> = { refer: 30, unsure: 60, retake: 30 }
export function due(s: Scan): Date | null {
  const d = DUE_DAYS[overall(s)]
  return d === undefined || s.referral === 'seen' ? null : new Date(+s.time + d * 864e5)
}
// Whole days past due (negative = days left); null when nothing is due.
export function daysLate(s: Scan, now = new Date()) {
  const d = due(s)
  return d ? Math.floor((+now - +d) / 864e5) : null
}

// Over-read vs AI. 'missed' = the AI cleared a patient the clinician would not: the kind to review first.
export type Agreement = 'agree' | 'missed' | 'over' | 'other'
export function agreement(s: Scan): Agreement | null {
  if (!s.overread || s.imported) return null
  const ai = overall(s), dr = s.overread
  if (ai === dr) return 'agree'
  if (ai === 'clear') return 'missed'
  return ai === 'refer' && dr === 'clear' ? 'over' : 'other'
}

export const RESULT_TEXT: Record<Result, { short: string; long: string }> = {
  clear: { short: 'Clear', long: 'Negative for referable DR' },
  refer: { short: 'Refer', long: 'Positive — refer to ophthalmology' },
  unsure: { short: 'Unsure', long: 'Unsure — refer for human grading' },
  retake: { short: 'Retake', long: 'Ungradable — retake or refer' },
}

// Triage order for sorting: the most urgent answer first.
export const PRIORITY: Record<Result, number> = { refer: 0, unsure: 1, retake: 2, clear: 3 }

export const BILL_RATE = 50 // USD per CPT 92229 scan (mock payer rate)

// Overall answer for a patient: any referable eye wins, then an unreadable eye, then an unsure one.
export function overall(s: Pick<Scan, 'od' | 'os'>): Result {
  const r = [s.od.result, s.os.result]
  for (const k of ['refer', 'retake', 'unsure'] as const) if (r.includes(k)) return k
  return 'clear'
}

// An unreadable scan is not billed; an imported photo was never screened by the device, so no CPT 92229 either.
export const billable = (s: Scan) => overall(s) !== 'retake' && !s.imported

export function age(dob: string, on = new Date()) {
  const d = new Date(dob + 'T00:00:00')
  let a = on.getFullYear() - d.getFullYear()
  if (on < new Date(on.getFullYear(), d.getMonth(), d.getDate())) a--
  return a
}

// Small seeded random generator so the mock archive is the same on every load.
export function rng(seed: number) {
  let t = seed >>> 0
  return () => {
    t = (t + 0x6d2b79f5) >>> 0
    let x = Math.imul(t ^ (t >>> 15), 1 | t)
    x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x
    return ((x ^ (x >>> 14)) >>> 0) / 4294967296
  }
}

const clearEye = (seed: number, g = 94): Eye => ({ result: 'clear', finding: 'No referable DR', gradability: g, seed, lesions: 0 })
const eye = (result: Result, finding: string, gradability: number, seed: number, lesions = 0, haze = false, reason?: RetakeReason): Eye =>
  ({ result, finding, gradability, seed, lesions, haze, reason })

function at(daysAgo: number, h: number, m: number) {
  const d = new Date()
  d.setDate(d.getDate() - daysAgo)
  d.setHours(h, m, 0, 0)
  return d
}

const OPS = ['K. Alvarez, RN', 'D. Mensah, MA', 'Dr. R. Iyer']

type Row = [string, string, 'F' | 'M', number, number, Eye, Eye, Ehr, Referral]
// name, dob, sex, hour, minute, OD, OS, EHR, referral
const TODAY: Row[] = [
  ['Maria Gonzalez', '1968-03-14', 'F', 15, 42, clearEye(11, 95), eye('refer', 'Moderate NPDR suspected', 96, 12, 14), 'review', 'none'],
  ['Walter Jensen', '1948-07-02', 'M', 15, 20, clearEye(21, 88), eye('retake', 'Small pupil — image too dark', 31, 22, 0, true, 'small_pupil'), 'review', 'none'],
  ['Gloria Washington', '1953-11-27', 'F', 14, 58, eye('refer', 'Moderate NPDR suspected', 92, 31, 11), clearEye(32, 93), 'review', 'none'],
  ['Emily Novak', '1982-01-19', 'F', 14, 31, clearEye(41, 98), clearEye(42, 97), 'exported', 'none'],
  ['Ahmed Haddad', '1966-05-08', 'M', 13, 47, clearEye(51), clearEye(52, 92), 'exported', 'none'],
  ['Kevin O’Brien', '1977-09-30', 'M', 13, 5, clearEye(61, 97), clearEye(62, 96), 'exported', 'none'],
  ['Susan Park', '1974-02-11', 'F', 11, 52, clearEye(71, 93), clearEye(72, 95), 'pending', 'none'],
  ['Daniel Morales', '1960-12-03', 'M', 11, 26, clearEye(81, 90), eye('unsure', 'Borderline — possible mild NPDR', 84, 82, 4), 'review', 'none'],
  ['Priya Natarajan', '1987-06-22', 'F', 10, 49, clearEye(91, 99), clearEye(92, 98), 'exported', 'none'],
  ['Thomas Becker', '1971-04-16', 'M', 10, 18, clearEye(101, 95), clearEye(102, 94), 'exported', 'none'],
  ['Linda Okafor', '1964-08-09', 'F', 9, 54, eye('refer', 'Severe NPDR suspected', 90, 111, 26), eye('refer', 'Moderate NPDR suspected', 94, 112, 15), 'pending', 'sent'],
  ['Robert Chen', '1955-10-12', 'M', 9, 31, eye('retake', 'Media opacity — cataract likely', 38, 121, 0, true, 'cataract'), clearEye(122, 91), 'review', 'none'],
  ['Aisha Rahman', '1979-03-05', 'F', 9, 4, clearEye(131, 97), clearEye(132, 96), 'exported', 'none'],
  ['James Whitfield', '1962-01-28', 'M', 8, 37, clearEye(141, 94), clearEye(142, 95), 'exported', 'none'],
]

function mrn(i: number) {
  return 'LPC-' + String(204817 + i * 7919).slice(-6)
}

export const TODAY_SCANS: Scan[] = TODAY.map(([name, dob, sex, h, m, od, os, ehr, referral], i) => ({
  id: 'T' + i, name, mrn: mrn(i), dob, sex, time: at(0, h, m), od, os, ehr, referral,
  operator: OPS[i % 3], device: 'Pi-Scanner #01',
}))

// Older scans for the archive and referrals pages, generated once from a fixed seed.
const FIRST = ['Carmen', 'David', 'Helen', 'Marcus', 'Rosa', 'Frank', 'Nadia', 'George', 'Irene', 'Samuel', 'Teresa', 'Victor',
  'Joan', 'Luis', 'Patricia', 'Omar', 'Diane', 'Henry', 'Grace', 'Raymond', 'Lucia', 'Bernard', 'Yvonne', 'Arthur']
const LAST = ['Ruiz', 'Kowalski', 'Nguyen', 'Brooks', 'Delgado', 'Murphy', 'Haddad', 'Foster', 'Castillo', 'Lindqvist', 'Adeyemi',
  'Russo', 'Patel', 'Sullivan', 'Moreno', 'Fischer', 'Kim', 'Ortega', 'Bennett', 'Yamamoto', 'Shapiro', 'Duarte', 'Hughes', 'Ibrahim']

function archive(): Scan[] {
  const r = rng(2026)
  const out: Scan[] = []
  for (let i = 0; i < 36; i++) {
    const roll = r()
    const pick = (): Eye => {
      const s = Math.floor(r() * 1e6)
      if (roll < 0.15 && r() < 0.7) return eye('refer', r() < 0.7 ? 'Moderate NPDR suspected' : 'Severe NPDR suspected', 85 + Math.floor(r() * 14), s, 10 + Math.floor(r() * 16))
      if (roll > 0.95) return eye('retake', 'Media opacity — cataract likely', 30 + Math.floor(r() * 15), s, 0, true, 'cataract')
      if (roll > 0.9) return eye('unsure', 'Borderline — possible mild NPDR', 80 + Math.floor(r() * 10), s, 4)
      return clearEye(s, 86 + Math.floor(r() * 13))
    }
    let od = pick(), os = pick()
    if (roll < 0.15 && od.result !== 'refer' && os.result !== 'refer') os = eye('refer', 'Moderate NPDR suspected', 93, Math.floor(r() * 1e6), 13)
    const sc = { od, os }
    const res = overall(sc)
    const refs: Referral[] = ['sent', 'viewed', 'booked', 'seen']
    const daysAgo = 1 + Math.floor(i * 1.6)
    out.push({
      id: 'A' + i,
      name: FIRST[i % FIRST.length] + ' ' + LAST[(i * 7) % LAST.length],
      mrn: mrn(40 + i),
      dob: `${1945 + Math.floor(r() * 45)}-${String(1 + Math.floor(r() * 12)).padStart(2, '0')}-${String(1 + Math.floor(r() * 28)).padStart(2, '0')}`,
      sex: r() < 0.5 ? 'F' : 'M',
      time: at(daysAgo, 8 + Math.floor(r() * 9), Math.floor(r() * 60)),
      od, os,
      ehr: res === 'retake' ? 'review' : 'exported',
      referral: res === 'refer' || res === 'unsure' ? refs[Math.min(3, Math.floor(i / 6))] : 'none',
      operator: OPS[i % 3],
      device: i % 4 === 3 ? 'Pi-Scanner #02' : 'Pi-Scanner #01',
      // Signed earlier with the clinician agreeing; a few disagreements are set just below.
      overread: res === 'retake' ? undefined : res,
      contacts: res !== 'clear' && daysAgo > 35 ? [{ at: at(daysAgo - 34, 10, 15), what: 'Called, no answer' }] : undefined,
    })
  }
  const first = (r: Result) => out.find((s) => overall(s) === r && s.overread === r)!
  first('clear').overread = 'refer' // AI cleared, clinician referred: a possible miss
  first('clear').overread = 'unsure'
  first('refer').overread = 'clear' // over-call
  return out
}

export const ARCHIVE_SCANS = archive()

export const SPECIALISTS = [
  { id: 'r1', name: 'Dr. Elena Vasquez, MD', org: 'Lakewood Retina Associates', wait: '~2 weeks' },
  { id: 'r2', name: 'Dr. Samuel Okoye, MD', org: 'Front Range Eye Center', wait: '~3 weeks' },
  { id: 'r3', name: 'Dr. Hannah Lee, OD', org: 'Mile High Vision (comprehensive)', wait: '~1 week' },
]

export const CLINICS = ['Lakewood Primary Care Clinic', 'Golden Family Health', 'Arvada Community Clinic']

export const DEVICES = [
  { id: 'Pi-Scanner #01', status: 'online' as const, sync: '2m ago', room: 'Exam room 3', model: 'rig1 · 1 view', software: 'v0.4.2', scansToday: 13, scansMonth: 118, storage: 34 },
  { id: 'Pi-Scanner #02', status: 'charging' as const, sync: '3h ago', room: 'Nurse station', model: 'rig1 · 1 view', software: 'v0.4.2', scansToday: 1, scansMonth: 24, storage: 12 },
  { id: 'Pi-Scanner #03', status: 'offline' as const, sync: '6 days ago', room: 'Satellite office', model: 'rig1 · 1 view', software: 'v0.3.9', scansToday: 0, scansMonth: 0, storage: 71 },
]

// Drift watch: each device's weekly answer mix for the last 8 weeks (mock; oldest first).
// Pi-Scanner #02's retake share jumps in the last week, as a smudged lens or a new operator would cause.
export interface Week { start: Date; n: number; refer: number; unsure: number; retake: number }
export type Share = 'refer' | 'unsure' | 'retake'
export const WEEKS: Record<string, Week[]> = Object.fromEntries(DEVICES.map((d, k) => {
  const r = rng(700 + k)
  const weeks = Array.from({ length: 8 }, (_, w): Week => {
    const n = d.status === 'offline' && w >= 6 ? 0 : [30, 20, 12][k] + Math.floor(r() * 6)
    const draw = (p: number) => Array.from({ length: n }, r).filter((x) => x < p).length
    return { start: at(7 * (7 - w) + 6, 0, 0), n, refer: draw(0.19), unsure: draw(0.07), retake: draw(0.06) }
  })
  if (k === 1) weeks[7].retake = Math.round(weeks[7].n * 0.3)
  return [d.id, weeks]
}))

// Alarm when last week's share is more than 3 standard errors from the device's own earlier weeks (a p-chart).
export function drift(weeks: Week[], k: Share) {
  const last = weeks[weeks.length - 1], base = weeks.slice(0, -1)
  const n0 = base.reduce((a, w) => a + w.n, 0)
  if (!last.n || !n0) return null
  const p0 = base.reduce((a, w) => a + w[k], 0) / n0, p = last[k] / last.n
  return { p, p0, alarm: Math.abs(p - p0) > 3 * Math.sqrt((p0 * (1 - p0)) / last.n) }
}

// Ungradable photos per operator, last 30 days (mock totals). rescued = retaken and read the same day.
// shortcut: fixed numbers, compute from real scans once a backend stores them.
export const OPERATOR_QUALITY = [
  { op: 'K. Alvarez, RN', scans: 142, retakes: { small_pupil: 6, cataract: 4, blur: 2, glare: 1 }, rescued: 8 },
  { op: 'D. Mensah, MA', scans: 118, retakes: { small_pupil: 14, cataract: 3, blur: 9, glare: 5 }, rescued: 17 },
  { op: 'Dr. R. Iyer', scans: 64, retakes: { small_pupil: 2, cataract: 3, blur: 0, glare: 1 }, rescued: 3 },
] satisfies { op: string; scans: number; retakes: Record<RetakeReason, number>; rescued: number }[]

// HEDIS "Eye Exam for Patients With Diabetes": registry size and patients screened this year (mock).
export const HEDIS = { registry: 420, screened: 328 } // 78%

// Billing batch for this month: today's billable scans plus earlier ones, 129 in all (= $6,450 at $50).
export const MONTH_BILLABLE = 129
export function billingRows(today: Scan[]) {
  const rows = today.filter(billable).map((s) => ({ date: s.time, name: s.name, mrn: s.mrn, result: overall(s) }))
  const r = rng(92229)
  const now = new Date()
  for (let i = rows.length; i < MONTH_BILLABLE; i++) {
    const d = new Date(now.getFullYear(), now.getMonth(), 1 + Math.floor(r() * Math.max(1, now.getDate() - 1)), 8 + Math.floor(r() * 9), Math.floor(r() * 60))
    rows.push({
      date: d,
      name: FIRST[Math.floor(r() * FIRST.length)] + ' ' + LAST[Math.floor(r() * LAST.length)],
      mrn: mrn(200 + i),
      result: r() < 0.19 ? 'refer' : 'clear',
    })
  }
  return rows.sort((a, b) => +b.date - +a.date)
}

export const fmtTime = (d: Date) => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
export const fmtDate = (d: Date) => d.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })
