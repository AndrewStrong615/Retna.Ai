// The result in plain words for the patient, in their language, with both retina pictures. Printable.
// More languages: add a block to TEXT (every key is needed).
import { useState } from 'react'
import { Printer } from 'lucide-react'
import { Retina } from './Retina.tsx'
import { overall, due, nextScreen, type Scan, type Result } from './data.ts'
import { Modal, btn } from './ui.tsx'

type Lang = 'en' | 'es'
const TEXT: Record<Lang, { name: string; title: string; right: string; left: string; by: (d: string) => string; result: Record<Result, string>; next: string; care: string; safety: string; call: string }> = {
  en: {
    name: 'English',
    title: 'Your diabetic eye screening result',
    right: 'Right eye', left: 'Left eye',
    by: (d) => `Please see an eye doctor by ${d}.`,
    result: {
      clear: 'Good news: the photos of your eyes show no diabetic eye disease that needs a specialist.',
      refer: 'The photos show changes at the back of the eye caused by diabetes. They can be treated, and treatment works best early.',
      unsure: 'We could not be sure from the photos. To be safe, an eye doctor should check your eyes with a full exam.',
      retake: 'We could not get a clear enough photo of your eye. This is common and is not a diagnosis. Please come back for new photos, or see an eye doctor.',
    },
    next: 'Your next eye photo:',
    care: 'Keeping your blood sugar, blood pressure and cholesterol in range protects your eyes.',
    safety: 'This screening is not a full eye exam. If your vision changes, call an eye doctor right away.',
    call: 'Questions? Call',
  },
  es: {
    name: 'Español',
    title: 'Resultado de su examen de ojos por diabetes',
    right: 'Ojo derecho', left: 'Ojo izquierdo',
    by: (d) => `Por favor, vea a un oftalmólogo antes del ${d}.`,
    result: {
      clear: 'Buenas noticias: las fotos de sus ojos no muestran enfermedad de los ojos por diabetes que necesite un especialista.',
      refer: 'Las fotos muestran cambios en el fondo del ojo causados por la diabetes. Se pueden tratar, y el tratamiento funciona mejor a tiempo.',
      unsure: 'No pudimos estar seguros con las fotos. Para su seguridad, un oftalmólogo debe revisar sus ojos con un examen completo.',
      retake: 'No pudimos tomar una foto suficientemente clara de su ojo. Esto es común y no es un diagnóstico. Por favor, regrese para tomar nuevas fotos o vea a un oftalmólogo.',
    },
    next: 'Su próxima foto de los ojos:',
    care: 'Mantener el azúcar en la sangre, la presión arterial y el colesterol en rango protege sus ojos.',
    safety: 'Esta prueba no es un examen completo de los ojos. Si su vista cambia, llame a un oftalmólogo de inmediato.',
    call: '¿Preguntas? Llame a',
  },
}

export function LetterModal({ scan, clinic, onClose }: { scan: Scan; clinic: string; onClose: () => void }) {
  const [lang, setLang] = useState<Lang>('en')
  const t = TEXT[lang], ov = overall(scan)
  const fmt = (d: Date) => d.toLocaleDateString(lang, { month: 'long', day: 'numeric', year: 'numeric' })
  const by = due(scan), months = nextScreen(scan).months
  return (
    <Modal title="Patient letter" onClose={onClose} wide>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3">
        <div className="flex rounded-lg bg-slate-100 p-0.5" role="group" aria-label="Language">
          {(Object.keys(TEXT) as Lang[]).map((l) => (
            <button key={l} onClick={() => setLang(l)} aria-pressed={lang === l}
              className={`rounded-md px-3 py-1 text-xs font-medium ${lang === l ? 'bg-white shadow-sm' : 'text-slate-600'}`}>{TEXT[l].name}</button>
          ))}
        </div>
        <button className={btn.primary} onClick={() => print()}><Printer className="size-4" /> Print / Save as PDF</button>
      </div>
      <div className="bg-slate-100 p-4">
        <article data-print lang={lang} className="mx-auto max-w-[620px] space-y-4 bg-white p-8 text-[15px] leading-relaxed text-slate-900 shadow-sm ring-1 ring-slate-200">
          <header>
            <div className="text-xs font-semibold tracking-wide text-slate-500">{clinic.toUpperCase()}</div>
            <h1 className="mt-1 text-2xl font-semibold">{t.title}</h1>
            <p className="text-slate-600">{scan.name} · {fmt(scan.time)}</p>
          </header>
          <div className="grid grid-cols-2 gap-4">
            {([[t.right, scan.od, 'OD'], [t.left, scan.os, 'OS']] as const).map(([label, eye, side]) => (
              <figure key={side}>
                <Retina eye={eye} side={side} className="aspect-square w-full rounded-lg" />
                <figcaption className="mt-1 text-center text-sm text-slate-600">{label}</figcaption>
              </figure>
            ))}
          </div>
          <p className="text-lg font-medium">{t.result[ov]}</p>
          {by && <p className="rounded-lg bg-amber-50 p-3 font-semibold text-amber-900">{t.by(fmt(by))}</p>}
          {!by && months && <p className="font-semibold">{t.next} {fmt(new Date(+scan.time + months * 30.44 * 864e5))}</p>}
          <p>{t.care}</p>
          <p className="text-sm text-slate-600">{t.safety}</p>
          <p className="text-sm text-slate-600">{t.call} {clinic}.</p>
          <p className="border-t border-slate-200 pt-2 text-[11px] text-slate-400">DEMO · mock patient · Aetheris is not a cleared medical device</p>
        </article>
      </div>
    </Modal>
  )
}
