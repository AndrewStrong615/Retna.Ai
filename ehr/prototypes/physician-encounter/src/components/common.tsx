import type { Eye, Source } from "../types";

export const EyeBadge = ({ eye, short = false }: { eye: Eye | "OU"; short?: boolean }) =>
  eye === "OU" ? <span className="badge demo">OU · both</span>
    : <span className={`badge ${eye.toLowerCase()}`}>{eye}{short ? "" : eye === "OD" ? " · right" : " · left"}</span>;

export const SOURCE_LABEL: Record<Source, string> = {
  dictation: "Dictated", technician: "Technician", previous: "Prior note", assistant: "AI draft", physician: "Edited by you",
};
export const SourceTag = ({ source }: { source: Source }) => <span className={`tag ${source}`}>{SOURCE_LABEL[source]}</span>;

export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const fmtDate = (iso: string | null) => (iso ? `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}` : "Date missing");
export const fmtShort = (iso: string) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ’${iso.slice(2, 4)}`;
