"use client";
// What a part of a page says when it could not be loaded, after api() has already asked again by itself: what is missing, why, and one button that
// loads this part only. For reads only: a save has rules of its own for a lost answer. A press only, never by itself: that would count as somebody
// working at a screen nobody looks at, and keep its session alive.
// Keep it in the page also while there is nothing to say (err = ""): it then shows nothing.
import { useState } from "react";

export function TryAgain({ what, err, again }: { what: string; err: string; again: () => unknown }) {
  const [busy, setBusy] = useState(false);
  const press = async () => { if (busy) return; setBusy(true); try { await again(); } finally { setBusy(false); } };
  // not disabled while it asks: a button that is switched off under the finger loses the keyboard's place
  return err ? <p className="bad" role="alert" data-testid="try-again">{what} {err} <button type="button" className="mini" onClick={() => void press()}>{busy ? "Trying…" : "Try again"}</button></p> : null;
}
