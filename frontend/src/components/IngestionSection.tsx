import { fmtBytes, fmtCount, fmtPercent, fmtRelative, fmtTime, versionLabel } from "../lib/format";
import type { IngestionView, Project } from "../lib/types";
import { Card, CopyButton, Empty, Stat, StatRow } from "./ui";

interface Props {
  ingestion?: IngestionView;
  project: Project;
  busy: boolean;
  onRegenerateKey: () => void;
}

function examplePayload(project: Project, modelVersion: number): string {
  const features = Object.fromEntries(project.feature_schema.map((feature) => [feature.name, feature.type === "numerical" ? 0 : "value"]));
  const event = {
    event_id: "evt-0001",
    producer_id: "model-server-a",
    model_version: modelVersion,
    prediction_time: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
    features,
    prediction: project.label_values[0] ?? "label",
  };
  return JSON.stringify({ events: [event] }, null, 2);
}

function exampleCurl(project: Project, ingestion: IngestionView): string {
  const modelVersion = project.deployed_version ?? ingestion.known_model_versions.at(-1) ?? 1;
  const body = examplePayload(project, modelVersion).replace(/'/g, "'\\''");
  return [
    `curl -X POST "${window.location.origin}${ingestion.endpoint}" \\`,
    `  -H "X-API-Key: ${ingestion.api_key_prefix}…" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '${body}'`,
  ].join("\n");
}

export default function IngestionSection({ ingestion, project, busy, onRegenerateKey }: Props) {
  if (!ingestion) return <Empty>Loading ingestion…</Empty>;
  const { events, storage } = ingestion;
  const storageColor = storage.full ? "#ef4444" : storage.used_share >= 0.8 ? "#f59e0b" : "#38bdf8";
  const curl = exampleCurl(project, ingestion);

  return (
    <div className="stack">
      <div className="metric-grid">
        {[
          { label: "Received", count: events.received_total },
          { label: "Duplicates", count: events.duplicate_total },
          { label: "Rejected", count: events.rejected_total },
          { label: "Stored", count: events.stored },
          { label: "Waiting for batch", count: events.pending },
          { label: "Skipped", count: events.skipped },
        ].map((counter) => (
          <div className="metric" key={counter.label}>
            <div className="metric-label">{counter.label}</div>
            <div className="metric-value">{fmtCount(counter.count)}</div>
          </div>
        ))}
      </div>
      <p className="note">
        Last event {fmtRelative(events.last_received_at)}. Skipped events belonged to a model version that is no longer deployed.
        {ingestion.scheduler.job && ` Monitoring job ${ingestion.scheduler.job}${ingestion.scheduler.queue_position ? ` (queue #${ingestion.scheduler.queue_position})` : ""}.`}
      </p>

      <Card title="Events by producer">
        {ingestion.producer_counts.length === 0 ? (
          <Empty>No producer events received yet</Empty>
        ) : (
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Producer ID</th><th className="num">Stored events</th><th>Last received</th></tr></thead>
              <tbody>
                {ingestion.producer_counts.map((producer) => (
                  <tr key={producer.producer_id}>
                    <td>{producer.producer_id}</td>
                    <td className="num">{fmtCount(producer.stored_events)}</td>
                    <td>{fmtRelative(producer.last_received_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="note">Producer IDs are supplied by your trusted gateway. Keep the SentinelML project key at the gateway and validate each upstream service there.</p>
      </Card>

      <Card title="Storage">
        <div className="progress" aria-label="Storage usage">
          <div className="progress-fill" style={{ width: `${Math.min(100, storage.used_share * 100)}%`, background: storageColor }} />
        </div>
        <p className="note">
          {fmtBytes(storage.used_bytes)} of {fmtBytes(storage.cap_bytes)} ({fmtPercent(storage.used_share)}).
          {storage.full ? " Full: new events are refused (HTTP 507)." : storage.warning ? " Above 80%: events are refused at the cap." : ""} Raw events
          are kept {ingestion.retention_days} days.
        </p>
      </Card>

      <Card title="Send events">
        <StatRow>
          <Stat label="Project ID">{project.id}</Stat>
          <Stat label="Endpoint">
            <code className="wrap-anywhere">POST {ingestion.endpoint}</code>
          </Stat>
          <Stat label="API key">
            <code>{ingestion.api_key_prefix}…</code>
          </Stat>
          <Stat label="Max events / request">{fmtCount(ingestion.max_events_per_request)}</Stat>
          <Stat label="Known model versions">{ingestion.known_model_versions.map(versionLabel).join(", ") || "—"}</Stat>
        </StatRow>
        <div className="secret-row">
          <pre className="code-block">{curl}</pre>
          <CopyButton text={curl} />
        </div>
        <p className="note">Replace the key placeholder with the full API key shown when the project was created or the key was regenerated. Include a stable producer_id in every event.</p>
        <button className="btn btn-danger btn-sm" disabled={busy} onClick={onRegenerateKey}>
          Regenerate API key
        </button>
      </Card>

      <div className="grid-2x2">
        <Card title="Rejection reasons">
          {ingestion.rejection_reasons.length === 0 ? (
            <Empty>No rejected events</Empty>
          ) : (
            <div className="table-scroll" style={{ maxHeight: 300 }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Reason</th>
                    <th className="num">Count</th>
                  </tr>
                </thead>
                <tbody>
                  {ingestion.rejection_reasons.map((rejection) => (
                    <tr key={rejection.reason}>
                      <td className="cell-wrap">{rejection.reason}</td>
                      <td className="num">{fmtCount(rejection.occurrences)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card title="Recent rejections">
          {ingestion.recent_rejections.length === 0 ? (
            <Empty>No rejected events</Empty>
          ) : (
            <div className="table-scroll" style={{ maxHeight: 300 }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Received</th>
                    <th>event_id</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {ingestion.recent_rejections.map((rejection) => (
                    <tr key={rejection.id}>
                      <td>{fmtTime(rejection.received_at)}</td>
                      <td className="cell-name" title={rejection.event_id ?? undefined}>{rejection.event_id ?? "—"}</td>
                      <td className="cell-wrap">{rejection.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
