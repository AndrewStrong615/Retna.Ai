import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// base './' so the built folder works from any path (Pi web server, static host, preview link).
export default defineConfig({ base: './', plugins: [react(), tailwindcss()] })
