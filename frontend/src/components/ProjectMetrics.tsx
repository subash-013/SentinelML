import type { ReactNode } from "react";
import { fmt, fmtCount, fmtRelative, fmtTime, humanize, overallStatusColor, signalColor, versionLabel } from "../lib/format";
import type { OverallStatus, ProjectSummary } from "../lib/types";
import { Dot, StatusText } from "./ui";

/** Overall states in which per-signal statuses would be stale or misleading. */
const INACTIVE_STATES: OverallStatus[] = ["Setting up", "Paused", "Failed", "Archived", "Waiting for data", "No data"];

function MetricCard({ label, headline, children }: { label: string; headline: ReactNode; children?: ReactNode }) {
  return (
    <div className="metric metric-card">
      <div className="metric-label">{label}</div>
      <div className="metric-headline">{headline}</div>
      {children && <div className="metric-details">{children}</div>}
    </div>
  );
}

function SignalHeadline({ status, overall }: { status: string; overall: OverallStatus }) {
  if (INACTIVE_STATES.includes(overall)) {
    const color = overallStatusColor(overall);
    return (
      <span className="severity-text" style={{ color }}>
        <Dot color={color} />
        {overall}
      </span>
    );
  }
  return <StatusText status={status} />;
}

export default function ProjectMetrics({ summary }: { summary: ProjectSummary }) {
  const { overall_status: overall, data_drift: dataDrift, prediction_drift: predictionDrift, performance, events, batches } = summary;
  const { project, retraining, scheduler } = summary;
  const hasBatch = summary.latest_batch !== null;
  const inactive = INACTIVE_STATES.includes(overall);
  const lastBatchNote = (status: string) =>
    inactive && hasBatch ? <div style={{ color: signalColor(status) }}>Last batch: {humanize(status)}</div> : null;

  return (
    <section className="section project-metrics" aria-label="Project Metrics">
      <div className="section-static-header">
        <h2>Project Metrics</h2>
      </div>
      <div className="metric-grid">
        <MetricCard label="Latest rolling performance" headline={<SignalHeadline status={performance.status} overall={overall} />}>
          {inactive && performance.evaluated_at && <div style={{ color: signalColor(performance.status) }}>Last evaluation: {humanize(performance.status)}</div>}
          <div>
            {performance.primary_metric} {fmt(performance.value, 3)} vs baseline {fmt(performance.baseline, 3)}
          </div>
          {performance.drop !== undefined && performance.drop !== null && (
            <div style={{ color: performance.drop > 0 ? "#fca5a5" : undefined }}>
              {performance.drop > 0 ? "Drop" : "Gain"} {fmt(Math.abs(performance.drop) * 100, 1)} pts
            </div>
          )}
          <div>{fmtCount(performance.labelled_events)} labelled (minimum {fmtCount(performance.min_labels)})</div>
          {performance.evaluated_at && <div>Evaluated {fmtTime(performance.evaluated_at)} · {versionLabel(performance.model_version)}</div>}
          {performance.status === "unknown" && performance.reason && <div className="muted">{performance.reason}</div>}
          <div className="muted">Updated when a batch is processed</div>
        </MetricCard>

        <MetricCard label="Data drift" headline={<SignalHeadline status={dataDrift.status} overall={overall} />}>
          {lastBatchNote(dataDrift.status)}
          <div>
            {dataDrift.n_drifted ?? "—"} / {dataDrift.n_features} features drifted
          </div>
          <div>Global PSI {fmt(dataDrift.global_psi, 3)}</div>
        </MetricCard>

        <MetricCard label="Prediction drift" headline={<SignalHeadline status={predictionDrift.status} overall={overall} />}>
          {lastBatchNote(predictionDrift.status)}
          <div>PSI {fmt(predictionDrift.psi, 3)}</div>
          <div className="muted">Informational only</div>
        </MetricCard>

        <MetricCard label="Model" headline={project.deployed_version ? `Deployed ${versionLabel(project.deployed_version)}` : "None deployed"}>
          <div>Baseline {versionLabel(project.baseline_version)}</div>
          {!project.has_model && <div className="muted">Monitoring only (no uploaded model)</div>}
          {summary.pending_approval !== null && <div style={{ color: "#fdba74" }}>v{summary.pending_approval} pending approval</div>}
          {summary.awaiting_deployment !== null && <div style={{ color: "#7dd3fc" }}>v{summary.awaiting_deployment} awaiting deployment</div>}
        </MetricCard>

        <MetricCard label="Events" headline={fmtCount(events.received_total)}>
          <div>{summary.production_data.status === "waiting" ? "No data received yet" :
            summary.production_data.status === "stale" ? "No recent data" : "Recently received data"}</div>
          <div>Stale after {summary.production_data.stale_after_hours} hours without events</div>
          <div>{fmtCount(events.pending)} waiting for a batch</div>
          <div title={events.last_received_at ?? undefined}>Last event {fmtRelative(events.last_received_at)}</div>
          {scheduler.job && (
            <div>
              Job {scheduler.job}
              {scheduler.queue_position ? ` (queue #${scheduler.queue_position})` : ""}
            </div>
          )}
        </MetricCard>

        <MetricCard label="Drift events" headline={fmtCount(batches.drift_events)}>
          <div>of {fmtCount(batches.total)} batches</div>
          <div style={{ color: batches.critical > 0 ? "#fca5a5" : undefined }}>{fmtCount(batches.critical)} critical</div>
        </MetricCard>

        <MetricCard label="Retraining" headline={retraining ? humanize(retraining.status) : "No requests"}>
          {!project.settings.retraining_enabled && <div className="muted">Automatic retraining is off</div>}
          {retraining?.candidate_version && <div>Candidate v{retraining.candidate_version}</div>}
          {retraining?.detail && <div className="clamp" title={retraining.detail}>{retraining.detail}</div>}
        </MetricCard>
      </div>
    </section>
  );
}
