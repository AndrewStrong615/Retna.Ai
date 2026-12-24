"use client";
// What a part of a page says when it could not be loaded, after api() has already asked again by itself: what is missing, why, and one button that
// loads this part only. It also tries by itself when the wireless comes back. For reads only: a save has rules of its own for a lost answer.
// Keep it in the page also while there is nothing to say (err = ""): it then shows nothing.
import { useEffect, useRef, useState } from "react";

export function TryAgain({ what, err, again }: { what: string; err: string; again: () => unknown }) {
  const [busy, setBusy] = useState(false), press = useRef(async () => {});
  press.current = async () => { if (busy || !err) return; setBusy(true); try { await again(); } finally { setBusy(false); } };
  useEffect(() => {
    const back = () => void press.current();
    addEventListener("online", back); return () => removeEventListener("online", back);
  }, []);
  // not disabled while it asks: a button that is switched off under the finger loses the keyboard's place
  return err ? <p className="bad" role="alert" data-testid="try-again">{what} {err} <button type="button" className="mini" onClick={() => void press.current()}>{busy ? "Trying…" : "Try again"}</button></p> : null;
}
