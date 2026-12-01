import { fmt, fmtSigned, fmtTime, humanize, versionLabel } from "../lib/format";
import type { ApprovalStatus, DeploymentStatus, Metrics, ModelStage, ModelVersion, ModelsView, Project } from "../lib/types";
import { Card, Dot, Empty, Pill, type PillTone } from "./ui";

export type ModelDecision = "approve" | "decline" | "rollback";

interface Props {
  models?: ModelsView;
  project: Project;
  busy: boolean;
  onDecision: (version: number, decision: ModelDecision) => void;
}

const STAGE_TONE: Record<ModelStage, PillTone> = { production: "green", candidate: "blue", archived: "grey", rejected: "red" };
const APPROVAL_TONE: Record<ApprovalStatus, PillTone> = {
  not_required: "grey",
  pending: "orange",
  approved: "green",
  declined: "red",
  not_eligible: "grey",
};
const APPROVAL_LABEL: Record<ApprovalStatus, string> = {
  not_required: "No approval needed",
  pending: "Pending approval",
  approved: "Approved",
  declined: "Declined",
  not_eligible: "Not eligible",
};
const DEPLOYMENT_TONE: Record<DeploymentStatus, PillTone> = {
  not_deployed: "grey",
  awaiting: "orange",
  deployed: "green",
  failed: "red",
  replaced: "grey",
  rolled_back: "grey",
};
const DEPLOYMENT_LABEL: Record<DeploymentStatus, string> = {
  not_deployed: "Not deployed",
  awaiting: "Awaiting deployment",
  deployed: "Deployed",
  failed: "Deployment failed",
  replaced: "Replaced",
  rolled_back: "Rolled back",
};

const canApprove = (version: ModelVersion) => version.approval_status === "pending";
const canRollBack = (version: ModelVersion) => version.deployed_at !== null && !version.is_deployed;

function MetricList({ metrics, primaryMetric }: { metrics: Metrics; primaryMetric: string }) {
  const entries = Object.entries(metrics);
  if (entries.length === 0) return <span className="muted">—</span>;
  return (
    <span className="metric-list">
      {entries.map(([name, value]) => (
        <span key={name} className={name === primaryMetric ? "primary-metric" : undefined}>
          {name} {fmt(value, 4)}
        </span>
      ))}
    </span>
  );
}

function Comparison({ version }: { version: ModelVersion }) {
  const comparison = version.comparison;
  if (!comparison) return null;
  const metricNames = Array.from(new Set([...Object.keys(comparison.candidate), ...Object.keys(comparison.current)]));
  return (
    <div className="comparison">
      <h4 className="card-subtitle">
        Holdout comparison vs v{comparison.current_version} ({comparison.holdout_rows.toLocaleString("en-US")} holdout rows,{" "}
        {comparison.training_rows.toLocaleString("en-US")} training rows)
      </h4>
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>Metric</th>
              <th className="num">Candidate v{version.version}</th>
              <th className="num">Current v{comparison.current_version}</th>
              <th className="num">Difference</th>
            </tr>
          </thead>
          <tbody>
            {metricNames.map((name) => {
              const candidate = comparison.candidate[name] ?? null;
              const current = comparison.current[name] ?? null;
              return (
                <tr key={name} className={name === comparison.primary_metric ? "row-important" : undefined}>
                  <td>{name}</td>
                  <td className="num">{fmt(candidate, 4)}</td>
                  <td className="num">{fmt(current, 4)}</td>
                  <td className="num">{candidate !== null && current !== null ? fmtSigned(candidate - current, 4) : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="note">
        {comparison.primary_metric} improvement {fmtSigned(comparison.improvement, 4)}; required {fmtSigned(comparison.min_improvement, 4)} →{" "}
        <strong style={{ color: comparison.eligible ? "#4ade80" : "#fca5a5" }}>{comparison.eligible ? "eligible" : "not eligible"}</strong>
      </p>
    </div>
  );
}

function VersionCard({ version, project, busy, onDecision }: { version: ModelVersion; project: Project; busy: boolean; onDecision: Props["onDecision"] }) {
  const primaryMetric = project.primary_metric;
  return (
    <div className={`version-card ${version.is_deployed ? "deployed" : ""}`}>
      <div className="version-head">
        <strong className="version-name">v{version.version}</strong>
        <span className="muted small">{humanize(version.source)}</span>
        <Pill tone={STAGE_TONE[version.stage] ?? "grey"}>{humanize(version.stage)}</Pill>
        {version.approval_status !== "not_required" && (
          <Pill tone={APPROVAL_TONE[version.approval_status] ?? "grey"}>{APPROVAL_LABEL[version.approval_status] ?? humanize(version.approval_status)}</Pill>
        )}
        <Pill tone={DEPLOYMENT_TONE[version.deployment_status] ?? "grey"} title={version.deployment_detail ?? undefined}>
          {DEPLOYMENT_LABEL[version.deployment_status] ?? humanize(version.deployment_status)}
        </Pill>
        {version.is_deployed && <Pill tone="green">Serving</Pill>}
        {version.is_baseline && <Pill tone="blue">Monitoring baseline</Pill>}
        <span className="version-actions">
          {canApprove(version) && project.has_model && (
            <button className="btn btn-start btn-sm" disabled={busy} onClick={() => onDecision(version.version, "approve")}>
              Approve
            </button>
          )}
          {canApprove(version) && (
            <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => onDecision(version.version, "decline")}>
              Decline
            </button>
          )}
          {canRollBack(version) && project.has_model && (
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onDecision(version.version, "rollback")}>
              Roll back to v{version.version}
            </button>
          )}
          {version.mlflow_url && (
            <a className="btn btn-ghost btn-sm" href={version.mlflow_url} target="_blank" rel="noopener noreferrer">
              Open in MLflow ↗
            </a>
          )}
        </span>
      </div>
      <div className="version-body">
        <div>
          <span className="stat-label">Measured metrics </span>
          <MetricList metrics={version.metrics} primaryMetric={primaryMetric} />
        </div>
        {Object.keys(version.user_provided_metrics).length > 0 && (
          <div>
            <span className="stat-label">User-provided metrics (not verified) </span>
            <MetricList metrics={version.user_provided_metrics} primaryMetric={primaryMetric} />
          </div>
        )}
        {version.baseline && (
          <div className="small">
            Baseline: {version.baseline.row_count.toLocaleString("en-US")} rows, predictions {version.baseline.predictions_source === "generated" ? "generated in the sandbox" : "user-provided"}
          </div>
        )}
        <Comparison version={version} />
        {version.deployment_status === "failed" && version.deployment_detail && <div className="form-error">{version.deployment_detail}</div>}
        <div className="muted small">
          Created {fmtTime(version.created_at)}
          {version.decided_at && ` · decided ${fmtTime(version.decided_at)}${version.decided_by ? ` by ${version.decided_by}` : ""}`}
          {version.deployed_at && ` · deployed ${fmtTime(version.deployed_at)}`}
          {version.retraining_request_id !== null && ` · retraining request #${version.retraining_request_id}`}
        </div>
      </div>
    </div>
  );
}

export default function ModelsSection({ models, project, busy, onDecision }: Props) {
  if (!models) return <Empty>Loading models…</Empty>;
  const aliasMismatch = models.production_alias !== null && models.production_alias !== models.deployed_version;
  return (
    <div className="stack">
      <Card>
        <div className="models-overview">
          <span>
            MLflow production alias <strong>{versionLabel(models.production_alias)}</strong>
          </span>
          <span>
            Deployed (reported by model service) <strong>{versionLabel(models.deployed_version)}</strong>
          </span>
          {aliasMismatch && <Pill tone="orange">Alias moved; waiting for the model service</Pill>}
          <span>
            Retraining <strong>{models.retraining_enabled ? "enabled" : "disabled"}</strong>
          </span>
          <span title={models.sandbox.detail}>
            <Dot color={models.sandbox.available ? "#22c55e" : "#ef4444"} />
            Sandbox {models.sandbox.available ? "available" : "unavailable"}
          </span>
          {models.mlflow && (
            <a className="link" href={models.mlflow.model_url} target="_blank" rel="noopener noreferrer">
              {models.mlflow.model_name} in MLflow ↗
            </a>
          )}
        </div>
        {!project.has_model && <p className="note">Monitoring-only project: there is no model in MLflow to approve or roll back.</p>}
      </Card>

      {models.versions.length === 0 ? (
        <Empty>No model versions yet</Empty>
      ) : (
        <div className="version-list">
          {models.versions.map((version) => (
            <VersionCard key={version.version} version={version} project={project} busy={busy} onDecision={onDecision} />
          ))}
        </div>
      )}

      <Card title="Retraining requests">
        {models.retraining_requests.length === 0 ? (
          <Empty>No retraining requests</Empty>
        ) : (
          <div className="table-scroll" style={{ maxHeight: 320 }}>
            <table className="table">
              <thead>
                <tr>
                  <th className="num">#</th>
                  <th>Created</th>
                  <th>Trigger</th>
                  <th className="num">Trigger batch</th>
                  <th className="num">Data since batch</th>
                  <th>Status</th>
                  <th className="num">Labelled events</th>
                  <th>Candidate</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {models.retraining_requests.map((request) => (
                  <tr key={request.id}>
                    <td className="num">{request.id}</td>
                    <td>{fmtTime(request.created_at)}</td>
                    <td>{humanize(request.trigger)}</td>
                    <td className="num">{request.trigger_batch}</td>
                    <td className="num">{request.data_since_batch}</td>
                    <td>{humanize(request.status)}</td>
                    <td className="num">{request.labelled_events.toLocaleString("en-US")}</td>
                    <td>{versionLabel(request.candidate_version)}</td>
                    <td className="cell-wrap">{request.detail ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
