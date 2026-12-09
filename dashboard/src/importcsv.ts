// Bulk import: read a patient list exported from the clinic's own EHR / PACS and match its rows to photo files.
// A small CSV reader (quoted cells, "" inside quotes, commas or semicolons, \r\n or \n), so any EHR / PACS export works.
export function parseCsv(text: string): string[][] {
  const sep = (text.split('\n')[0].match(/;/g)?.length ?? 0) > (text.split('\n')[0].match(/,/g)?.length ?? 0) ? ';' : ','
  const rows: string[][] = []
  let row: string[] = [], cell = '', q = false
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (q) { if (c === '"' && text[i + 1] === '"') { cell += '"'; i++ } else if (c === '"') q = false; else cell += c }
    else if (c === '"') q = true
    else if (c === sep) { row.push(cell); cell = '' }
    else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(cell); rows.push(row); row = []; cell = '' }
    else cell += c
  }
  if (cell || row.length) { row.push(cell); rows.push(row) }
  return rows.filter((r) => r.some((v) => v.trim()))
}

// Column names differ between systems: accept the common ones (case and spaces ignored).
export const COLS: Record<string, string[]> = {
  name: ['name', 'patient', 'patientname', 'fullname'],
  dob: ['dob', 'birthdate', 'dateofbirth'],
  sex: ['sex', 'gender'],
  mrn: ['mrn', 'patientid', 'id', 'medicalrecordnumber'],
  od: ['od', 'odfile', 'righteye', 'right', 'odimage'],
  os: ['os', 'osfile', 'lefteye', 'left', 'osimage'],
  taken: ['date', 'taken', 'scandate', 'studydate', 'photodate'],
}
export const norm = (h: string) => h.toLowerCase().replace(/[^a-z]/g, '')
const base = (p: string) => p.split(/[\\/]/).pop()!.toLowerCase()

export type BulkRow = { line: number; name: string; dob: string; sex: 'F' | 'M'; mrn: string; od?: File; os?: File; taken?: Date; problem?: string }
// Match each CSV row to its two photos by file name; a row with any problem is listed, not imported.
export function matchRows(table: string[][], files: File[]): BulkRow[] {
  const [head, ...body] = table
  const at = Object.fromEntries(Object.entries(COLS).map(([k, names]) => [k, head.findIndex((h) => names.includes(norm(h)))]))
  const byName = new Map(files.map((f) => [f.name.toLowerCase(), f]))
  return body.map((r, i) => {
    const get = (k: string) => (at[k] >= 0 ? (r[at[k]] ?? '').trim() : '')
    const dob = get('dob'), t = get('taken')
    const row: BulkRow = { line: i + 2, name: get('name'), dob, sex: /^f/i.test(get('sex')) ? 'F' : 'M', mrn: get('mrn'),
      od: byName.get(base(get('od'))), os: byName.get(base(get('os'))), taken: t ? new Date(t) : undefined }
    if (!row.name) row.problem = 'no name'
    else if (!/^\d{4}-\d{2}-\d{2}$/.test(dob) || isNaN(+new Date(dob))) row.problem = 'date of birth must be YYYY-MM-DD'
    else if (!row.od || !row.os) row.problem = `photo not found: ${!row.od ? get('od') || '(no OD file)' : get('os') || '(no OS file)'}`
    else if (row.taken && isNaN(+row.taken)) row.problem = 'scan date not readable'
    return row
  })
}

