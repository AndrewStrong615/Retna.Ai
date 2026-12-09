import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { App } from './App.tsx'

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)

// PWA: offline cache. Not in dev, and quietly skipped where service workers are not allowed (e.g. inside a frame).
if (import.meta.env.PROD && 'serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(() => {})
