"use client";
// The one place that says what became of a save without an answer, on every page: lib/api.ts sends it again with the same number and tells here how it stands.
// When it cannot be found out, the page where the button is says so.
import { useEffect, useRef, useState } from "react";
import { SAVING } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";

export function SaveNotice() {
  const [what, setWhat] = useState(""), now = useRef("");
  useEffect(() => {
    const hear = (e: Event) => { now.current = (e as CustomEvent).detail; setWhat(now.current); };
    addEventListener(SAVING, hear); return () => removeEventListener(SAVING, hear);
  }, []);
  useEffect(() => askBeforeLeaving(() => (now.current === "checking" ? "The last save has no answer yet. Leave now, and nobody finds out whether it arrived. Leave anyway?" : "")), []);
  useEffect(() => { if (what !== "saved") return; const t = setTimeout(() => setWhat(""), 5000); return () => clearTimeout(t); }, [what]);
  return <div role="status">{what && <div className="savenote" data-testid="save-notice" data-s={what}>{what === "saved" ? "Saved. Only the answer was late." : "No answer from the server. Checking whether it was saved…"}</div>}</div>;
}
