// Feature flag for the new physician workspace. Build-time (Next inlines NEXT_PUBLIC_*): off unless the build sets it to "1".
export const WORKSPACE_ENABLED = process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE === "1";
