// Self-check of the mock data and the rules the dashboard relies on. Run: npm run check
import assert from 'node:assert/strict'
import { TODAY_SCANS, ARCHIVE_SCANS, overall, billable, billingRows, age, MONTH_BILLABLE, BILL_RATE, HEDIS, DEVICES,
  due, daysLate, agreement, drift, WEEKS, OPERATOR_QUALITY, history, nextScreen, eyesDisagree, CARE_GAPS, toGoal } from './data.ts'
import { parseCsv, matchRows } from './importcsv.ts'

const res = TODAY_SCANS.map(overall)
assert.equal(TODAY_SCANS.length, 14, 'scans today')
assert.equal(res.filter((r) => r === 'refer').length, 3, 'referable today')
assert.equal(Math.round((3 / 14) * 100), 21)
assert.equal(TODAY_SCANS.filter((s) => s.ehr === 'pending').length, 2, 'pending EHR export')
assert.equal(MONTH_BILLABLE * BILL_RATE, 6450, 'month revenue')
assert.equal(billingRows(TODAY_SCANS).length, MONTH_BILLABLE, 'billing rows')
assert.equal(Math.round((HEDIS.screened / HEDIS.registry) * 100), 78, 'HEDIS rate')
assert.equal(DEVICES.reduce((n, d) => n + d.scansToday, 0), 14, 'device scans add up')

// overall(): refer beats retake beats unsure beats clear
const e = (result: any) => ({ result, finding: '', gradability: 90, seed: 1, lesions: 0 })
assert.equal(overall({ od: e('retake'), os: e('refer') }), 'refer')
assert.equal(overall({ od: e('unsure'), os: e('retake') }), 'retake')
assert.equal(overall({ od: e('clear'), os: e('unsure') }), 'unsure')
assert.equal(overall({ od: e('clear'), os: e('clear') }), 'clear')
assert.equal(billable({ ...TODAY_SCANS[1] }), false, 'ungradable scan not billed')

assert.equal(age('1960-12-10', new Date(2026, 11, 9)), 65, 'birthday tomorrow')
assert.equal(age('1960-12-09', new Date(2026, 11, 9)), 66, 'birthday today')
assert.equal(new Set(ARCHIVE_SCANS.map((s) => s.id)).size, ARCHIVE_SCANS.length)
// Imported photos were never screened by the device: never billed as CPT 92229.
assert.equal(billable({ ...TODAY_SCANS.find((s) => overall(s) === 'clear')!, imported: true }), false, 'imported not billed')
// Bulk import: quoted cells, semicolons, other systems' column names, photos matched by file name (any folder, any case).
{
  const t = parseCsv('Patient Name;Date of Birth;Gender;Patient ID;Right Eye;Left Eye\r\n"Doe, Jane";1961-04-02;Female;1001;C:\\pics\\A_OD.JPG;a_os.jpg\r\nBob;1961-13-40;M;1002;b_od.jpg;b_os.jpg\r\n')
  assert.deepEqual(t[1].slice(0, 2), ['Doe, Jane', '1961-04-02'])
  const rows = matchRows(t, ['a_od.jpg', 'A_OS.jpg', 'b_od.jpg'].map((n) => new File(['x'], n)))
  assert.equal(rows[0].problem, undefined, 'row 1 ready')
  assert.equal(rows[0].sex, 'F'); assert.equal(rows[0].mrn, '1001'); assert.equal(rows[0].od?.name, 'a_od.jpg')
  assert.match(rows[1].problem ?? '', /date of birth/)
  assert.equal(parseCsv('a,"b ""q"""\n1,2')[0][1], 'b "q"')
}
// Follow-up: refer is due 30 days after the scan; 'seen' closes it; clear never comes due.
{
  const s = { ...TODAY_SCANS[0], time: new Date(2026, 0, 1, 12), referral: 'sent' as const }
  assert.equal(overall(s), 'refer')
  assert.equal(due(s)!.getDate(), 31)
  assert.equal(daysLate(s, new Date(2026, 1, 5, 12)), 5)
  assert.equal(due({ ...s, referral: 'seen' }), null)
  assert.equal(due(TODAY_SCANS.find((x) => overall(x) === 'clear')!), null)
  assert.ok(ARCHIVE_SCANS.some((x) => (daysLate(x) ?? 0) > 0), 'some mock referrals are overdue')
}
// Over-read: AI clear vs clinician refer is a possible miss; imported scans have no AI to agree with.
{
  const c = TODAY_SCANS.find((x) => overall(x) === 'clear')!
  assert.equal(agreement({ ...c, overread: 'refer' }), 'missed')
  assert.equal(agreement({ ...c, overread: 'clear' }), 'agree')
  assert.equal(agreement({ ...TODAY_SCANS[0], overread: 'clear' }), 'over')
  assert.equal(agreement({ ...c, overread: 'refer', imported: true }), null)
  assert.equal(ARCHIVE_SCANS.filter((x) => agreement(x) === 'missed').length, 2, 'mock possible misses')
}
// Drift: only Pi-Scanner #02's retake share raises an alarm; the offline device has no last week to judge.
{
  const alarms = DEVICES.flatMap((d) => (['refer', 'unsure', 'retake'] as const).filter((k) => drift(WEEKS[d.id], k)?.alarm).map((k) => d.id + ' ' + k))
  assert.deepEqual(alarms, ['Pi-Scanner #02 retake'])
  assert.equal(drift(WEEKS['Pi-Scanner #03'], 'retake'), null)
  const flat = Array.from({ length: 8 }, () => ({ start: new Date(), n: 100, refer: 20, unsure: 5, retake: 5 }))
  assert.equal(drift(flat, 'refer')!.alarm, false)
  assert.equal(drift([...flat.slice(0, 7), { ...flat[0], refer: 40 }], 'refer')!.alarm, true)
  assert.ok(OPERATOR_QUALITY.every((o) => o.rescued <= Object.values(o.retakes).reduce((a, b) => a + b) - o.retakes.cataract), 'rescues only fixable')
}
// History: earlier visits have fewer lesions (prefix of today's, so new ones can be ringed); imported scans have none.
{
  const m = TODAY_SCANS[0], h = history(m)
  assert.equal(h.length, 2)
  assert.ok(h[0].os.lesions < m.os.lesions && h[1].os.lesions === 0)
  assert.equal(history({ ...m, imported: true }).length, 0)
}
// Risk forecast (demo rule): referred -> eye doctor decides; two risk factors -> 6 months; low risk twice clear -> 24.
{
  const c = TODAY_SCANS.find((x) => overall(x) === 'clear')!
  assert.equal(nextScreen(TODAY_SCANS[0]).months, null)
  assert.equal(nextScreen({ ...c, labs: { a1c: 9.5, dmYears: 20, sbp: 130 } }).months, 6)
  assert.equal(nextScreen({ ...c, labs: { a1c: 9.5, dmYears: 3, sbp: 130 } }).months, 12)
  assert.equal(nextScreen({ ...c, labs: { a1c: 7.1, dmYears: 3, sbp: 130 } }).months, 24)
  assert.equal(nextScreen({ ...c, labs: { a1c: 8.4, dmYears: 3, sbp: 130 } }).months, 12)
  assert.equal(nextScreen({ ...c, labs: undefined }).months, 12)
}
// Other-eye check: one clear and one clearly referable eye; two referable eyes are not flagged.
{
  const e = (result: any, lesions: number) => ({ result, finding: '', gradability: 90, seed: 1, lesions })
  assert.equal(eyesDisagree({ od: e('clear', 0), os: e('refer', 14) }), true)
  assert.equal(eyesDisagree({ od: e('refer', 12), os: e('refer', 26) }), false)
  assert.equal(eyesDisagree({ od: e('clear', 0), os: e('refer', 10) }), false)
}
// Care gaps: one row per unscreened registry patient; 80% of 420 = 336, 328 screened -> 8 to go.
assert.equal(CARE_GAPS.length, HEDIS.registry - HEDIS.screened)
assert.equal(new Set(CARE_GAPS.map((g) => g.mrn)).size, CARE_GAPS.length, 'unique MRNs')
assert.equal(toGoal(), 8)
console.log('data check: all passed')
