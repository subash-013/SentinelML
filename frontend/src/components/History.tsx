import { useState } from "react";
import type { ActivityItem, BatchListItem } from "../lib/types";
import { fmt, fmtCount, fmtTime, humanize, signalColor } from "../lib/format";
import { Empty, KeyValues, Tabs } from "./ui";

const ACTIVITY_KINDS = ["alert", "retraining", "approval", "deployment", "labels", "project"] as const;

const SEVERITY_COLORS: Record<string, string> = {
  info: "#38bdf8",
  healthy: "#22c55e",
  warning: "#f59e0b",
  critical: "#ef4444",
};
const severityColor = (severity: string) => SEVERITY_COLORS[severity] ?? "#64748b";

const BATCH_HEADLINE: Record<string, string> = {
  critical: "CRITICAL DRIFT DETECTED",
  warning: "WARNING",
  healthy: "HEALTHY",
};

function ActivityEntry({ item, onSelectBatch }: { item: ActivityItem; onSelectBatch: (batchNumber: number) => void }) {
  const content = (
    <>
      <div className="event-head">
        <span className="event-time">{fmtTime(item.created_at)}</span>
        <span className="pill pill-grey">{humanize(item.kind)}</span>
        <strong className="event-title" style={{ color: severityColor(item.severity) }}>
          {item.title}
        </strong>
      </div>
      <KeyValues values={item.details} />
      {item.batch_number !== null && <div className="event-line muted">Batch {item.batch_number} · click to inspect</div>}
    </>
  );
  const style = { borderLeftColor: severityColor(item.severity) };
  if (item.batch_number === null) {
    return (
      <div role="listitem" className="event" style={style}>
        {content}
      </div>
    );
  }
  const batchNumber = item.batch_number;
  return (
    <button role="listitem" className="event clickable" style={style} onClick={() => onSelectBatch(batchNumber)}>
      {content}
    </button>
  );
}

function ActivityList({
  items,
  kind,
  onKindChange,
  onSelectBatch,
}: {
  items: ActivityItem[];
  kind: string | null;
  onKindChange: (kind: string | null) => void;
  onSelectBatch: (batchNumber: number) => void;
}) {
  return (
    <>
      <label className="control inline">
        <span>Show</span>
        <select className="select" value={kind ?? ""} onChange={(event) => onKindChange(event.target.value || null)}>
          <option value="">All activity</option>
          {ACTIVITY_KINDS.map((activityKind) => (
            <option key={activityKind} value={activityKind}>
              {humanize(activityKind)}
            </option>
          ))}
        </select>
      </label>
      {items.length === 0 ? (
        <Empty>No activity yet</Empty>
      ) : (
        <div className="history" role="list">
          {items.map((item) => (
            <ActivityEntry key={item.id} item={item} onSelectBatch={onSelectBatch} />
          ))}
        </div>
      )}
    </>
  );
}

function driftSummary(batch: BatchListItem): string {
  if (batch.n_drifted === 0) return "No Drift Detected";
  return `${batch.n_drifted} feature${batch.n_drifted === 1 ? "" : "s"} drifted`;
}

function BatchHistory({ items, selected, onSelect }: { items: BatchListItem[]; selected: number | null; onSelect: (batchNumber: number) => void }) {
  if (items.length === 0) return <Empty>No batches analysed yet</Empty>;
  return (
    <div className="history" role="list">
      {items.map((batch) => {
        const color = signalColor(batch.data_drift_status);
        return (
          <button
            key={batch.batch_number}
            role="listitem"
            className={`event clickable ${selected === batch.batch_number ? "selected" : ""}`}
            style={{ borderLeftColor: color }}
            onClick={() => onSelect(batch.batch_number)}
            aria-pressed={selected === batch.batch_number}
          >
            <div className="event-head">
              <span className="event-time">{fmtTime(batch.created_at)}</span>
              <span className="event-dash">-</span>
              <strong style={{ color }}>{BATCH_HEADLINE[batch.data_drift_status] ?? humanize(batch.data_drift_status)}</strong>
              {batch.is_partial && <span className="pill pill-orange">Partial</span>}
            </div>
            <div className="event-line">
              Batch {batch.batch_number} | {driftSummary(batch)} | Global PSI: {fmt(batch.global_psi, 2)}
            </div>
            <div className="event-line muted">
              v{batch.model_version}
              <span className="sep">·</span>
              {fmtCount(batch.n_events)} events, {fmtCount(batch.labelled)} labelled
              <span className="sep">·</span>
              Action: {batch.action}
            </div>
          </button>
        );
      })}
    </div>
  );
}

type HistoryTab = "activity" | "batches";

interface Props {
  activity: ActivityItem[];
  activityKind: string | null;
  onActivityKindChange: (kind: string | null) => void;
  batches: BatchListItem[];
  selectedBatch: number | null;
  onSelectBatch: (batchNumber: number) => void;
}

export default function History({ activity, activityKind, onActivityKindChange, batches, selectedBatch, onSelectBatch }: Props) {
  const [tab, setTab] = useState<HistoryTab>("activity");
  return (
    <>
      <Tabs<HistoryTab>
        tabs={[
          { key: "activity", label: "Activity" },
          { key: "batches", label: "Batches" },
        ]}
        active={tab}
        onChange={setTab}
      />
      {tab === "activity" ? (
        <ActivityList items={activity} kind={activityKind} onKindChange={onActivityKindChange} onSelectBatch={onSelectBatch} />
      ) : (
        <BatchHistory items={batches} selected={selectedBatch} onSelect={onSelectBatch} />
      )}
    </>
  );
}
