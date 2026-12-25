// Which visit screen /visit opens. Build-time (Next inlines NEXT_PUBLIC_*): "1" = the new physician workspace, "0" = the classic screen, unset = DEFAULT.
// The new screen is the default since 2026-12-22 (andrew's yes; ENCOUNTER_WORKSPACE.md, "The switch"). The classic screen stays one press away on
// every visit ("Use the old visit screen"). To go back: "0" here.
const DEFAULT: "0" | "1" = "1";
export const WORKSPACE_ENABLED = (process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE || DEFAULT) === "1";
// Ambient (conversation) capture inside the workspace: build-time, off unless "1". Even when on, the server decides
// (GET /ambient/v1/capabilities 404 = the classic dictation flow, unchanged).
export const AMBIENT_ENABLED = process.env.NEXT_PUBLIC_AMBIENT === "1";

// The assistant beside the doctor ("Chart, last pressure right eye?"; lib/assistant): asks nothing of a server, writes nothing. OFF until andrew switches it on:
// a live clinical feature, and the patient hears it. On top of this build flag each device chooses for itself: off (default), on the screen, or aloud.
export const ASSISTANT_ENABLED = process.env.NEXT_PUBLIC_ASSISTANT === "1";
