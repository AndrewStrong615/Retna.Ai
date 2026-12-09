import { download } from './ui.tsx'
// Results in HL7 FHIR R4, the standard format EHRs (Epic, Oracle Health, athena...) take in, so a clinic keeps its own
// system and Aetheris writes back into it instead of the clinic moving its records. One "collection" Bundle per export:
// per scan a Patient, one Observation per eye and a DiagnosticReport that ties them together.
// shortcut: a file download only; a real link would POST this to the EHR's FHIR endpoint with SMART on FHIR sign-in.
import { overall, RESULT_TEXT, type Scan } from './data.ts'

const EYE = { od: { code: '362503005', display: 'Right eye structure' }, os: { code: '362502000', display: 'Left eye structure' } } // SNOMED CT

export function fhirBundle(scans: Scan[]) {
  const entry: { fullUrl: string; resource: Record<string, unknown> }[] = []
  for (const s of scans) {
    const pid = 'urn:uuid:' + crypto.randomUUID()
    const ov = overall(s)
    const icd = ov === 'refer' || ov === 'unsure' ? 'E11.319' : 'E11.9'
    entry.push({ fullUrl: pid, resource: {
      resourceType: 'Patient',
      identifier: [{ type: { text: 'MRN' }, value: s.mrn }],
      name: [{ text: s.name }], gender: s.sex === 'F' ? 'female' : 'male', birthDate: s.dob,
    } })
    const obs = (['od', 'os'] as const).map((k) => {
      const id = 'urn:uuid:' + crypto.randomUUID()
      entry.push({ fullUrl: id, resource: {
        resourceType: 'Observation', status: s.signed ? 'final' : 'preliminary',
        code: { text: 'Referable diabetic retinopathy screening result' },
        subject: { reference: pid }, effectiveDateTime: s.time.toISOString(),
        bodySite: { coding: [{ system: 'http://snomed.info/sct', ...EYE[k] }] },
        valueString: `${RESULT_TEXT[s[k].result].long}. ${s[k].finding}`,
        method: { text: s.imported ? 'Clinician grading of imported photo' : `Aetheris handheld, on-device AI (${s.device})` },
      } })
      return { reference: id }
    })
    entry.push({ fullUrl: 'urn:uuid:' + crypto.randomUUID(), resource: {
      resourceType: 'DiagnosticReport', status: s.signed ? 'final' : 'preliminary',
      code: s.imported ? { text: 'Retinal photo review' }
        : { coding: [{ system: 'http://www.ama-assn.org/go/cpt', code: '92229' }], text: 'Retinal imaging with point-of-care automated analysis' },
      subject: { reference: pid }, effectiveDateTime: s.time.toISOString(), issued: (s.signed?.at ?? new Date()).toISOString(),
      ...(s.signed && { resultsInterpreter: [{ display: s.signed.by }] }),
      result: obs, conclusion: RESULT_TEXT[ov].long,
      conclusionCode: [{ coding: [{ system: 'http://hl7.org/fhir/sid/icd-10-cm', code: icd }] }],
    } })
  }
  return { resourceType: 'Bundle', type: 'collection', timestamp: new Date().toISOString(), entry }
}

// FHIR R4 bundle file, the format EHRs exchange, so results go into the clinic's own system instead of ours.
export function exportFhir(scans: Scan[], name: string) {
  download(`aetheris_${name}_${new Date().toISOString().slice(0, 10)}_DEMO.fhir.json`,
    new Blob([JSON.stringify(fhirBundle(scans), null, 2)], { type: 'application/fhir+json' }))
}

