"use client";
// /visit?id=<encounter>. Two experiences behind one route:
//  - the classic visit screen (legacy.tsx): the default, unchanged;
//  - the new physician workspace (components/encounter/), shown ONLY when the build sets
//    NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1. Even then `&view=classic` opens the classic screen, so a physician can always
//    fall back to it (it covers everything the workspace does not yet do). See ehr/web/ENCOUNTER_WORKSPACE.md.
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
