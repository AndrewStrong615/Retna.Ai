// Self-check of the mock data and the rules the dashboard relies on. Run: npm run check
import assert from 'node:assert/strict'
import { TODAY_SCANS, ARCHIVE_SCANS, overall, billable, billingRows, age, MONTH_BILLABLE, BILL_RATE, HEDIS, DEVICES } from './data.ts'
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
console.log('data check: all passed')
