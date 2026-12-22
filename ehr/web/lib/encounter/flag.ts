// Which visit screen /visit opens. Build-time (Next inlines NEXT_PUBLIC_*): "1" = the new physician workspace, "0" = the classic screen, unset = DEFAULT.
// THE SWITCH: DEFAULT "0" -> "1" makes the new screen the one every normal build opens (ENCOUNTER_WORKSPACE.md, "The switch"). The classic screen
// stays one press away on every visit ("Use the old visit screen").
const DEFAULT: "0" | "1" = "0";
export const WORKSPACE_ENABLED = (process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE || DEFAULT) === "1";
// Ambient (conversation) capture inside the workspace: build-time, off unless "1". Even when on, the server decides
// (GET /ambient/v1/capabilities 404 = the classic dictation flow, unchanged).
export const AMBIENT_ENABLED = process.env.NEXT_PUBLIC_AMBIENT === "1";
