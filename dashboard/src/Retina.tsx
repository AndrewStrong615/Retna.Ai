// A retina drawn in code (no patient photos): fundus colour, optic disc, macula, branching vessels,
// and for referable eyes small haemorrhages and exudates near the macula. The image modes are SVG
// colour filters on the same drawing, so every mode shows the same eye.
import { useId, useMemo } from 'react'
import { rng, type Eye } from './data.ts'

export type Mode = 'color' | 'redfree' | 'nir'

const MATRIX: Record<Exclude<Mode, 'color'>, string> = {
  // red-free: the green channel only, contrast raised (vessels and bleeds go dark)
  redfree: '0 2.3 0 0 -0.18  0 2.3 0 0 -0.18  0 2.3 0 0 -0.18  0 0 0 1 0',
  // 850 nm near-infrared: mostly the red channel, flatter contrast
  nir: '0.75 0.25 0 0 -0.05  0.75 0.25 0 0 -0.05  0.75 0.25 0 0 -0.05  0 0 0 1 0',
}

interface Props {
  eye: Eye
  side: 'OD' | 'OS'
  mode?: Mode
  heat?: boolean
  brightness?: number
  contrast?: number
  className?: string
  newFrom?: number // ring every lesion drawn after the first newFrom (new since an earlier visit)
}

type Seg = { x1: number; y1: number; x2: number; y2: number; w: number; vein: boolean }
type Lesion = { x: number; y: number; s: number; rot: number; kind: 'ma' | 'blot' | 'ex' | 'cws'; n: number } // n = the lesion's draw order

function draw(eye: Eye, side: 'OD' | 'OS') {
  const r = rng(eye.seed)
  // Right eye: disc on the right of the picture (nasal side); left eye mirrored.
  const dir = side === 'OD' ? 1 : -1
  const disc = { x: 100 + dir * 33, y: 97 + (r() - 0.5) * 6 }
  const mac = { x: 100 - dir * 9, y: 100 + (r() - 0.5) * 4 }
  const segs: Seg[] = []

  // One vessel: short steps that wander and bend by `bend`, getting thinner towards the tip (tapered),
  // and now and then splitting off a thinner branch. Veins are wider and darker than arteries.
  function vessel(x: number, y: number, a: number, w: number, steps: number, bend: number, vein: boolean) {
    for (let i = 0; i < steps; i++) {
      a += bend + (r() - 0.5) * 0.22
      const nx = x + Math.cos(a) * 3.2, ny = y + Math.sin(a) * 3.2
      if ((nx - 100) ** 2 + (ny - 100) ** 2 > 97 ** 2) break
      const k = 1 - 0.6 * (i / steps)
      segs.push({ x1: x, y1: y, x2: nx, y2: ny, w: w * k, vein })
      x = nx; y = ny
      if (w * k > 0.55 && i > 3 && r() < 0.075) vessel(x, y, a + (r() < 0.5 ? -1 : 1) * (0.45 + r() * 0.55), w * k * 0.68, Math.floor((steps - i) * 0.8), bend * 0.3, vein)
    }
  }
  const t = dir === 1 ? Math.PI : 0 // temporal direction (towards the macula)
  // Four arcades, each an artery + vein pair leaving the disc side by side; two arch around the macula.
  for (const [ang, bend, w, n] of [[-1.2, 0.042, 2.2, 42], [1.2, -0.042, 2.2, 42], [Math.PI - 0.95, -0.03, 1.5, 20], [Math.PI + 0.95, 0.03, 1.5, 20]]) {
    const a0 = t + dir * ang, b = dir * bend
    // start on the disc's edge, not its centre, so the pairs do not cross over the disc
    const sx = disc.x + Math.cos(a0) * 3.5, sy = disc.y + Math.sin(a0) * 4.5
    vessel(sx, sy, a0 - 0.08, w * 1.25, n, b, true)
    vessel(sx, sy, a0 + 0.08, w * 0.85, n, b, false)
  }
  // Small macular branches pointing at (not into) the fovea.
  for (let k = 0; k < 4; k++) vessel(disc.x - dir * 5, disc.y + (r() - 0.5) * 8, t + (r() - 0.5) * 0.9, 0.7, 12, (r() - 0.5) * 0.06, k % 2 === 0)

  // Diabetic signs gather around the macula: microaneurysms, blot haemorrhages, exudate clusters,
  // and in heavier eyes cotton-wool spots near the arcades.
  const les: Lesion[] = []
  for (let i = 0; i < eye.lesions; i++) {
    const a = r() * Math.PI * 2, dist = 8 + r() * 44
    const x = mac.x + Math.cos(a) * dist, y = mac.y + Math.sin(a) * dist * 0.8
    const roll = r()
    if (roll < 0.35) les.push({ x, y, s: 0.55 + r() * 0.35, rot: 0, kind: 'ma', n: i })
    else if (roll < 0.65) les.push({ x, y, s: 1.3 + r() * 1.6, rot: r() * 180, kind: 'blot', n: i })
    else for (let j = 0; j < 3; j++) les.push({ x: x + (r() - 0.5) * 5, y: y + (r() - 0.5) * 4, s: 0.5 + r() * 0.8, rot: 0, kind: 'ex', n: i })
  }
  if (eye.lesions > 20) for (let i = 0; i < 3; i++) les.push({ x: mac.x + (r() - 0.5) * 70, y: mac.y + (r() < 0.5 ? -1 : 1) * (28 + r() * 10), s: 3 + r() * 2, rot: r() * 180, kind: 'cws', n: eye.lesions })
  return { disc, mac, segs, les }
}

export function Retina({ eye, side, mode = 'color', heat = false, brightness = 1, contrast = 1, className = '', newFrom }: Props) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const g = useMemo(() => draw(eye, side), [eye, side])
  // Heat: where the lesions are; a healthy eye stays almost uncoloured (as on the device).
  const heatSpots = eye.lesions
    ? [g.mac, ...g.les.filter((l) => l.kind === 'blot' || l.kind === 'cws')].map((p, i) => ({ ...p, rr: i === 0 ? 34 : 16 }))
    : [{ ...g.disc, rr: 14 }]
  const heatAlpha = eye.lesions ? 0.85 : 0.25
  // Near-infrared sees through a cloudy lens better, so the haze thins in that mode.
  const haze = eye.haze ? (mode === 'nir' ? 0.25 : 0.62) : 0

  return (
    <svg viewBox="0 0 200 200" className={className} role="img" aria-label={`${side} fundus, ${mode} view${heat ? ', with heat map' : ''}`}
      style={{ filter: `brightness(${brightness}) contrast(${contrast})` }}>
      <defs>
        <radialGradient id={`bg${id}`} cx={g.mac.x / 2 + '%'} cy="50%" r="60%">
          <stop offset="0" stopColor="#b5452a" />
          <stop offset="0.55" stopColor="#c8582c" />
          <stop offset="1" stopColor="#6d2213" />
        </radialGradient>
        <radialGradient id={`disc${id}`}>
          <stop offset="0" stopColor="#ffe6b0" />
          <stop offset="0.5" stopColor="#f0b46a" />
          <stop offset="0.8" stopColor="#d9844a" stopOpacity="0.5" />
          <stop offset="1" stopColor="#d9844a" stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`mac${id}`}>
          <stop offset="0" stopColor="#5e1a0e" stopOpacity="0.75" />
          <stop offset="1" stopColor="#5e1a0e" stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`heat${id}`}>
          <stop offset="0" stopColor="#fde047" stopOpacity="0.95" />
          <stop offset="0.35" stopColor="#ef4444" stopOpacity="0.75" />
          <stop offset="0.75" stopColor="#4c1d95" stopOpacity="0.35" />
          <stop offset="1" stopColor="#4c1d95" stopOpacity="0" />
        </radialGradient>
        <clipPath id={`clip${id}`}><circle cx="100" cy="100" r="97" /></clipPath>
        {mode !== 'color' && (
          <filter id={`f${id}`} colorInterpolationFilters="sRGB">
            <feColorMatrix type="matrix" values={MATRIX[mode]} />
            {mode === 'nir' && <feGaussianBlur stdDeviation="0.5" />}
          </filter>
        )}
        <filter id={`soft${id}`}><feGaussianBlur stdDeviation="2.2" /></filter>
        <filter id={`edge${id}`}><feGaussianBlur stdDeviation="0.35" /></filter>
        <filter id={`cws${id}`}><feGaussianBlur stdDeviation="1.1" /></filter>
        <filter id={`tex${id}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence type="fractalNoise" baseFrequency="0.09" numOctaves="3" seed={eye.seed % 97} />
          <feColorMatrix type="matrix" values="0 0 0 0 0.45  0 0 0 0 0.12  0 0 0 0 0.05  0 0 0 1.6 -0.45" />
        </filter>
        <radialGradient id={`vig${id}`}>
          <stop offset="0.7" stopColor="#000" stopOpacity="0" />
          <stop offset="1" stopColor="#1a0402" stopOpacity="0.55" />
        </radialGradient>
      </defs>
      <rect width="200" height="200" fill="#000" />
      <g clipPath={`url(#clip${id})`}>
        <g filter={mode !== 'color' ? `url(#f${id})` : undefined}>
          {eye.image ? <image href={eye.image} x="0" y="0" width="200" height="200" preserveAspectRatio="xMidYMid meet" /> : (
          <g filter={eye.haze ? `url(#soft${id})` : undefined}>
            <circle cx="100" cy="100" r="97" fill={`url(#bg${id})`} />
            {/* choroid: fine mottled texture under the retina */}
            <rect width="200" height="200" filter={`url(#tex${id})`} opacity="0.22" style={{ mixBlendMode: 'multiply' }} />
            <circle cx={g.disc.x} cy={g.disc.y} r="17" fill={`url(#disc${id})`} />
            <circle cx={g.mac.x} cy={g.mac.y} r="22" fill={`url(#mac${id})`} />
            <circle cx={g.mac.x} cy={g.mac.y} r="0.9" fill="#ffe9c9" opacity="0.7" />
            <g strokeLinecap="round">
              {g.segs.map((v, i) => <line key={i} x1={v.x1} y1={v.y1} x2={v.x2} y2={v.y2} strokeWidth={v.w} stroke={v.vein ? '#6a130c' : '#a3301c'} />)}
              {/* light reflex down the middle of the bigger arteries */}
              {g.segs.map((v, i) => !v.vein && v.w > 1.2 && <line key={'r' + i} x1={v.x1} y1={v.y1} x2={v.x2} y2={v.y2} strokeWidth={v.w * 0.25} stroke="#e98a62" opacity="0.55" />)}
            </g>
            <ellipse cx={g.disc.x + (side === 'OD' ? 1.5 : -1.5)} cy={g.disc.y} rx="4.2" ry="5" fill="#fff8e6" opacity="0.75" />
            {g.les.map((l, i) => {
              if (l.kind === 'ma') return <circle key={i} cx={l.x} cy={l.y} r={l.s} fill="#5a0a05" />
              if (l.kind === 'blot') return <ellipse key={i} cx={l.x} cy={l.y} rx={l.s} ry={l.s * 0.7} transform={`rotate(${l.rot} ${l.x} ${l.y})`} fill="#4a0905" opacity="0.85" filter={`url(#edge${id})`} />
              if (l.kind === 'ex') return <circle key={i} cx={l.x} cy={l.y} r={l.s} fill="#f6dc7a" />
              return <ellipse key={i} cx={l.x} cy={l.y} rx={l.s} ry={l.s * 0.65} transform={`rotate(${l.rot} ${l.x} ${l.y})`} fill="#f4ead8" opacity="0.7" filter={`url(#cws${id})`} />
            })}
            {/* lens vignette */}
            <circle cx="100" cy="100" r="97" fill={`url(#vig${id})`} />
          </g>)}
          {haze > 0 && <circle cx="100" cy="100" r="97" fill="#e8d9c8" opacity={haze} />}
        </g>
        {newFrom !== undefined && !eye.image && g.les.filter((l) => l.n >= newFrom).map((l, i) => (
          <circle key={'new' + i} cx={l.x} cy={l.y} r={l.s + 2.2} fill="none" stroke="#22d3ee" strokeWidth="0.8" />
        ))}
        {heat && !eye.image && heatSpots.map((p, i) => (
          <circle key={i} cx={p.x} cy={p.y} r={p.rr} fill={`url(#heat${id})`} opacity={heatAlpha} style={{ mixBlendMode: 'screen' }} />
        ))}
      </g>
    </svg>
  )
}
