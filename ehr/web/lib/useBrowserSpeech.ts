"use client";
// Dictation with the browser's built-in speech recognition (Chrome, Edge, Safari): nothing to download,
// text appears as you speak. Chrome and Edge send the audio to their own speech servers, so this is for
// the public demo (made-up patients) only. The real app keeps on-device Whisper (useDictation.ts),
// where audio never leaves the device. Same interface as useDictation, so the visit page can use either.
import { useCallback, useRef, useState } from "react";

export const hasBrowserSpeech = () =>
  typeof window !== "undefined" && !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);

const REASONS: Record<string, string> = {
  "not-allowed": "microphone permission was denied (click the lock icon in the address bar to allow it)",
  "service-not-allowed": "this browser does not allow speech recognition here",
  "audio-capture": "no microphone was found",
  network: "the browser's speech service could not be reached",
};

export function useBrowserSpeech(onCommit: (text: string) => void) {
  const [status, setStatus] = useState<"idle" | "loading" | "listening" | "error">("idle");
  const [partial, setPartial] = useState("");
  const [error, setError] = useState("");
  const rec = useRef<any>(null);
  const wanted = useRef(false); // true while the user wants to keep listening

  const start = useCallback(() => {
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    const r = new SR();
    r.lang = "en-US";
    r.continuous = true;      // keep going across pauses
    r.interimResults = true;  // grey text while a phrase is still being heard
    r.onresult = (e: any) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const text = e.results[i][0].transcript.trim();
        if (e.results[i].isFinal) { if (text) onCommit(text.endsWith(".") ? text : text + "."); }
        else interim += text + " ";
      }
      setPartial(interim.trim());
    };
    r.onerror = (e: any) => {
      if (e.error === "no-speech" || e.error === "aborted") return; // silence: just keep listening
      wanted.current = false;
      setError(REASONS[e.error] ?? e.error);
      setStatus("error");
    };
    // The browser ends a session after a pause; restart it until the user presses Stop.
    r.onend = () => {
      if (wanted.current) try { r.start(); } catch { /* already restarting */ }
      else { setPartial(""); setStatus((s) => (s === "error" ? s : "idle")); }
    };
    rec.current = r;
    wanted.current = true;
    setError("");
    setStatus("listening");
    try { r.start(); } catch (x: any) { setError(String(x?.message ?? x)); setStatus("error"); }
  }, [onCommit]);

  const stop = useCallback(() => {
    wanted.current = false;
    rec.current?.stop();
  }, []);

  return { status, progress: 0, fetching: false, partial, error, pending: status === "listening", start, stop };
}
