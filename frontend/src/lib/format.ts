import type { OverallStatus, ProjectStatus, SignalStatus } from "./types";

export const SIGNAL_COLOR: Record<SignalStatus, string> = {
  unknown: "#64748b",
  healthy: "#22c55e",
  warning: "#f59e0b",
  critical: "#ef4444",
};

export const SIGNAL_LABEL: Record<SignalStatus, string> = {
  unknown: "Unknown",
  healthy: "Healthy",
  warning: "Warning",
  critical: "Critical",
};

export const OVERALL_STATUS_COLOR: Record<OverallStatus, string> = {
  "Setting up": "#38bdf8",
  Paused: "#94a3b8",
  Failed: "#ef4444",
  Archived: "#64748b",
  "Waiting for data": "#a78bfa",
  "No data": "#f59e0b",
  Healthy: "#22c55e",
  Warning: "#f59e0b",
  Critical: "#ef4444",
};

export const PROJECT_STATUS_LABEL: Record<ProjectStatus, string> = {
  draft: "Setting up",
  active: "Active",
  paused: "Paused",
  failed: "Failed",
  archived: "Archived",
};

export const overallStatusColor = (status: string): string => OVERALL_STATUS_COLOR[status as OverallStatus] ?? "#64748b";
export const signalColor = (status: string): string => SIGNAL_COLOR[status as SignalStatus] ?? SIGNAL_COLOR.unknown;
export const signalLabel = (status: string): string => SIGNAL_LABEL[status as SignalStatus] ?? humanize(status);

/** "waiting_for_labels" -> "Waiting for labels". */
export function humanize(identifier: string): string {
  const spaced = identifier.replace(/[_-]+/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function fmt(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

export function fmtSigned(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;
}

export function fmtMeanShiftPercent(shift: number | null | undefined, referenceMean: number | null | undefined): string {
  if (shift == null || referenceMean == null || !Number.isFinite(shift) || !Number.isFinite(referenceMean)) return "—";
  if (Math.abs(referenceMean) < 1e-9) return "N/A";
  const percent = (shift / Math.abs(referenceMean)) * 100;
  return Number.isFinite(percent) ? `${fmtSigned(percent, 2)}%` : "N/A";
}

export function fmtP(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (value < 0.0001) return "<0.0001";
  return value.toFixed(4);
}

export function fmtPercent(share: number | null | undefined, digits = 1): string {
  if (share === null || share === undefined || Number.isNaN(share)) return "—";
  return `${(share * 100).toFixed(digits)}%`;
}

export function fmtCount(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString("en-US");
}

const pad = (part: number) => String(part).padStart(2, "0");

/** Local "YYYY-MM-DD HH:MM:SS" for an ISO timestamp (backend timestamps carry their UTC offset). */
export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return iso;
  return `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())} ${pad(moment.getHours())}:${pad(moment.getMinutes())}:${pad(moment.getSeconds())}`;
}

export function fmtRelative(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "never";
  const elapsedSeconds = Math.round((now - new Date(iso).getTime()) / 1000);
  if (Number.isNaN(elapsedSeconds)) return iso;
  if (elapsedSeconds < 5) return "just now";
  if (elapsedSeconds < 60) return `${elapsedSeconds}s ago`;
  if (elapsedSeconds < 3600) return `${Math.floor(elapsedSeconds / 60)} min ago`;
  if (elapsedSeconds < 86400) return `${Math.floor(elapsedSeconds / 3600)} h ago`;
  return `${Math.floor(elapsedSeconds / 86400)} d ago`;
}

export function fmtBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let scaled = bytes;
  let unitIndex = 0;
  while (scaled >= 1024 && unitIndex < units.length - 1) {
    scaled /= 1024;
    unitIndex += 1;
  }
  return `${scaled.toFixed(unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

export const versionLabel = (version: number | null | undefined): string => (version ? `v${version}` : "—");

/** PSI colour: green < warning, orange < threshold, red otherwise. */
export function psiColor(psi: number, warning: number, threshold: number): string {
  if (psi >= threshold) return SIGNAL_COLOR.critical;
  if (psi >= warning) return SIGNAL_COLOR.warning;
  return SIGNAL_COLOR.healthy;
}
