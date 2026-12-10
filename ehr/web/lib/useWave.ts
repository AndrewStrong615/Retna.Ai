"use client";
// Live microphone level for the waveform (draws on a canvas while active). Separate from the speech
// engine so it works with both Whisper and browser speech; audio is only measured, never stored.
import { useEffect, useRef } from "react";

export function useWave(active: boolean) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!active || !navigator.mediaDevices?.getUserMedia) return;
    let stop = false, raf = 0, ctx: AudioContext | null = null, stream: MediaStream | null = null;
    navigator.mediaDevices.getUserMedia({ audio: true }).then((s) => {
      if (stop) return s.getTracks().forEach((t) => t.stop());
      stream = s; ctx = new AudioContext();
      const an = ctx.createAnalyser(); an.fftSize = 256;
      ctx.createMediaStreamSource(s).connect(an);
      const data = new Uint8Array(an.frequencyBinCount);
      const bars: number[] = Array(32).fill(0);
      const draw = () => {
        an.getByteTimeDomainData(data);
        let peak = 0;
        for (const x of data) peak = Math.max(peak, Math.abs(x - 128));
        bars.shift(); bars.push(peak / 128);
        const c = canvas.current, g = c?.getContext("2d");
        if (c && g) {
          g.clearRect(0, 0, c.width, c.height); g.fillStyle = "#1f5fbf";
          const w = c.width / bars.length;
          bars.forEach((b, i) => { const h = Math.max(2, b * c.height * 1.6); g.fillRect(i * w + 1, (c.height - h) / 2, w - 2, Math.min(h, c.height)); });
        }
        raf = requestAnimationFrame(draw);
      };
      draw();
    }).catch(() => { /* permission errors are reported by the speech engine */ });
    return () => { stop = true; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()); ctx?.close(); };
  }, [active]);
  return canvas;
}
