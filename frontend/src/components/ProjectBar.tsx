import type { ProjectSummary, SystemStatus } from "../lib/types";
import type { AutoRefresh } from "./Workspace";
import { OverallStatusBadge } from "./ui";

export type ProjectAction = "pause" | "resume" | "archive" | "delete";

const REFRESH_INTERVALS = [2, 5, 10, 30, 60];

interface Props {
  summary: ProjectSummary;
  system?: SystemStatus;
  busy: boolean;
  autoRefresh: AutoRefresh;
  onAutoRefreshChange: (next: AutoRefresh) => void;
  onAction: (action: ProjectAction) => void;
  onRefresh: () => void;
  onEdit: () => void;
}

export default function ProjectBar({ summary, busy, autoRefresh, onAutoRefreshChange, onAction, onRefresh, onEdit }: Props) {
  const { project } = summary;
  return (
    <div className="project-bar">
      <div className="project-bar-row">
        <div className="project-title">
          <h2>{project.name}</h2>
          <OverallStatusBadge status={summary.overall_status} />
        </div>
        <div className="project-actions">
          <button className="btn btn-ghost btn-sm" onClick={onEdit}>Edit project</button>
          {project.status === "active" && (
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onAction("pause")}>
              ❚❚ Pause
            </button>
          )}
          {project.status === "paused" && (
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onAction("resume")}>
              ▶ Resume
            </button>
          )}
          {["active", "paused", "failed"].includes(project.status) && (
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onAction("archive")}>
              Archive
            </button>
          )}
          {["active", "paused"].includes(project.status) && <span className="field-hint">Archive to delete</span>}
          {["archived", "failed"].includes(project.status) && (
            <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => onAction("delete")}>
              Delete
            </button>
          )}
          <button className="btn btn-ghost btn-sm" onClick={onRefresh}>
            ↻ Refresh
          </button>
          <label className="auto-refresh">
            <span className="switch">
              <input
                type="checkbox"
                aria-label="Auto refresh"
                checked={autoRefresh.enabled}
                onChange={(event) => onAutoRefreshChange({ ...autoRefresh, enabled: event.target.checked })}
              />
              <span className="track" />
            </span>
            <span>Auto</span>
            <select
              className="select select-sm"
              aria-label="Refresh interval"
              value={autoRefresh.intervalSeconds}
              disabled={!autoRefresh.enabled}
              onChange={(event) => onAutoRefreshChange({ ...autoRefresh, intervalSeconds: Number(event.target.value) })}
            >
              {REFRESH_INTERVALS.map((seconds) => (
                <option key={seconds} value={seconds}>
                  {seconds}s
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
      {project.description && <p className="project-description">{project.description}</p>}
    </div>
  );
}
