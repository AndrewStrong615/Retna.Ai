// Feature flag for the new physician workspace. Build-time (Next inlines NEXT_PUBLIC_*): off unless the build sets it to "1".
export const WORKSPACE_ENABLED = process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE === "1";
// Ambient (conversation) capture inside the workspace: build-time, off unless "1". Even when on, the server decides
// (GET /ambient/v1/capabilities 404 = the classic dictation flow, unchanged).
export const AMBIENT_ENABLED = process.env.NEXT_PUBLIC_AMBIENT === "1";
