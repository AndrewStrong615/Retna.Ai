"use client";
// The one place that says what became of a save without an answer, on every page: lib/api.ts sends it again with the same number and tells here how it stands.
// When it cannot be found out, the page where the button is says so.
import { useEffect, useState } from "react";
import { SAVING } from "@/lib/api";

export function SaveNotice() {
  const [what, setWhat] = useState("");
  useEffect(() => {
    const hear = (e: Event) => setWhat((e as CustomEvent).detail);
    addEventListener(SAVING, hear); return () => removeEventListener(SAVING, hear);
  }, []);
  useEffect(() => { if (what !== "saved") return; const t = setTimeout(() => setWhat(""), 5000); return () => clearTimeout(t); }, [what]);
  return <div role="status">{what && <div className="savenote" data-testid="save-notice" data-s={what}>{what === "saved" ? "Saved. Only the answer was late." : "No answer from the server. Checking whether it was saved…"}</div>}</div>;
}
