"use client";
// /visit?id=<encounter>. Two experiences behind one route:
//  - the classic visit screen (legacy.tsx);
//  - the new physician workspace (components/encounter/), when the build has it on (lib/encounter/flag.ts says which one is
//    the default). Even then `&view=classic` opens the classic screen, one press away on every visit, and that screen has
//    the way back. See ehr/web/ENCOUNTER_WORKSPACE.md.
import { useEffect, useState } from "react";
import { qs } from "@/lib/api";
import { WORKSPACE_ENABLED } from "@/lib/encounter/flag";
import { EncounterWorkspace } from "@/components/encounter/Workspace";
import LegacyVisit from "./legacy";

export default function Visit() {
  const [view, setView] = useState<"" | "classic" | "workspace">("");
  useEffect(() => setView(WORKSPACE_ENABLED && qs("view") !== "classic" ? "workspace" : "classic"), []);
  if (!WORKSPACE_ENABLED) return <LegacyVisit />;   // flag off: exactly the old page, nothing else runs
  if (!view) return null;
  return view === "workspace" ? <EncounterWorkspace id={qs("id")} /> : <LegacyVisit />;
}
