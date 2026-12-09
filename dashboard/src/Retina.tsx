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
}

function draw(eye: Eye, side: 'OD' | 'OS') {
  const r = rng(eye.seed)
  // Right eye: disc on the right of the picture (nasal side); left eye mirrored.
  const dir = side === 'OD' ? 1 : -1
  const disc = { x: 100 + dir * 34, y: 96 + (r() - 0.5) * 6 }
  const mac = { x: 100 - dir * 8, y: 100 + (r() - 0.5) * 4 }
  const paths: { d: string; w: number }[] = []

  // One vessel: a wandering line from (x, y) that bends by `bend` per step and sometimes branches.
  function vessel(x: number, y: number, a: number, w: number, steps: number, bend: number) {
    let d = `M${x.toFixed(1)} ${y.toFixed(1)}`
    for (let i = 0; i < steps; i++) {
      a += bend + (r() - 0.5) * 0.28
      x += Math.cos(a) * 6
      y += Math.sin(a) * 6
      if ((x - 100) ** 2 + (y - 100) ** 2 > 98 ** 2) break
      d += ` L${x.toFixed(1)} ${y.toFixed(1)}`
      if (w > 0.7 && i > 1 && r() < 0.16) vessel(x, y, a + (r() < 0.5 ? -1 : 1) * (0.5 + r() * 0.5), w * 0.62, Math.floor(steps * 0.55), bend * 0.4)
    }
    paths.push({ d, w })
  }
  // Four main arcades leave the disc: two arch around the macula (temporal), two run nasally.
  const t = dir === 1 ? Math.PI : 0 // temporal direction
  vessel(disc.x, disc.y - 2, t - dir * 1.15, 2.6, 22, dir * 0.075)
  vessel(disc.x, disc.y + 2, t + dir * 1.15, 2.6, 22, -dir * 0.075)
  vessel(disc.x, disc.y - 2, t + Math.PI + dir * 0.9, 1.8, 10, -dir * 0.05)
  vessel(disc.x, disc.y + 2, t + Math.PI - dir * 0.9, 1.8, 10, dir * 0.05)
  for (let k = 0; k < 3; k++) vessel(disc.x, disc.y, t + (r() - 0.5) * 0.6, 0.9, 7, (r() - 0.5) * 0.1)

  // Lesions cluster around the macula: dot haemorrhages (red) and hard exudates (yellow).
  const dots: { x: number; y: number; s: number; kind: 'h' | 'e' }[] = []
  for (let i = 0; i < eye.lesions; i++) {
    const a = r() * Math.PI * 2, dist = 10 + r() * 42
    dots.push({ x: mac.x + Math.cos(a) * dist, y: mac.y + Math.sin(a) * dist * 0.8, s: 0.8 + r() * 1.8, kind: r() < 0.6 ? 'h' : 'e' })
  }
  return { disc, mac, paths, dots }
}

export function Retina({ eye, side, mode = 'color', heat = false, brightness = 1, contrast = 1, className = '' }: Props) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const g = useMemo(() => draw(eye, side), [eye, side])
  // Heat: where the lesions are; a healthy eye stays almost uncoloured (as on the device).
  const heatSpots = eye.lesions
    ? [g.mac, ...g.dots.filter((_, i) => i % 4 === 0)].map((p, i) => ({ ...p, rr: i === 0 ? 34 : 16 }))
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
          <stop offset="0" stopColor="#fff4cf" />
          <stop offset="0.45" stopColor="#f5c977" />
          <stop offset="1" stopColor="#e39a4f" stopOpacity="0" />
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
      </defs>
      <rect width="200" height="200" fill="#000" />
      <g clipPath={`url(#clip${id})`}>
        <g filter={mode !== 'color' ? `url(#f${id})` : undefined}>
          <g filter={eye.haze ? `url(#soft${id})` : undefined}>
            <circle cx="100" cy="100" r="97" fill={`url(#bg${id})`} />
            <circle cx={g.mac.x} cy={g.mac.y} r="20" fill={`url(#mac${id})`} />
            <g fill="none" stroke="#7a1a10" strokeLinecap="round" strokeLinejoin="round" opacity="0.9">
              {g.paths.map((p, i) => <path key={i} d={p.d} strokeWidth={p.w} />)}
            </g>
            <circle cx={g.disc.x} cy={g.disc.y} r="15" fill={`url(#disc${id})`} />
            <circle cx={g.disc.x + 1.5} cy={g.disc.y} r="4.5" fill="#fffbe9" opacity="0.8" />
            {g.dots.map((d, i) => d.kind === 'h'
              ? <circle key={i} cx={d.x} cy={d.y} r={d.s} fill="#4a0b06" />
              : <circle key={i} cx={d.x} cy={d.y} r={d.s * 0.8} fill="#f3d36b" />)}
          </g>
          {haze > 0 && <circle cx="100" cy="100" r="97" fill="#e8d9c8" opacity={haze} />}
        </g>
        {heat && heatSpots.map((p, i) => (
          <circle key={i} cx={p.x} cy={p.y} r={p.rr} fill={`url(#heat${id})`} opacity={heatAlpha} style={{ mixBlendMode: 'screen' }} />
        ))}
      </g>
    </svg>
  )
}
