import { fireEvent, render, screen } from "@testing-library/react";
import History from "./History";
import type { ActivityItem, BatchListItem } from "../lib/types";

const batch = (batchNumber: number, status: BatchListItem["data_drift_status"], drifted: number): BatchListItem => ({
  batch_number: batchNumber,
  model_version: 1,
  created_at: `2026-05-18T13:1${batchNumber}:00+00:00`,
  first_event_time: null,
  last_event_time: null,
  n_events: 500,
  is_partial: batchNumber === 1,
  data_drift_status: status,
  prediction_drift_status: "healthy",
  performance_status: "unknown",
  global_psi: 0.59,
  js_divergence: 0.1,
  n_drifted: drifted,
  n_features: 14,
  prediction_psi: 0.1,
  prediction_p: 0.5,
  action: status === "critical" ? "Retraining requested" : "None",
  labelled: 40,
});

const activity: ActivityItem[] = [
  { id: 2, created_at: "2026-05-18T13:20:00+00:00", kind: "alert", severity: "critical", title: "Critical: data drift in batch 3", batch_number: 3, details: { global_psi: 0.59 } },
  { id: 1, created_at: "2026-05-18T13:00:00+00:00", kind: "project", severity: "info", title: "Settings updated", batch_number: null, details: {} },
];

const renderHistory = (onSelectBatch = vi.fn(), onActivityKindChange = vi.fn()) =>
  render(
    <History
      activity={activity}
      activityKind={null}
      onActivityKindChange={onActivityKindChange}
      batches={[batch(3, "critical", 6), batch(2, "warning", 2), batch(1, "healthy", 0)]}
      selectedBatch={null}
      onSelectBatch={onSelectBatch}
    />,
  );

describe("History", () => {
  it("shows activity with details; items with a batch select that batch", () => {
    const onSelectBatch = vi.fn();
    renderHistory(onSelectBatch);
    expect(screen.getByText("global psi")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Critical: data drift in batch 3"));
    expect(onSelectBatch).toHaveBeenCalledWith(3);
    expect(screen.getByText("Settings updated").closest("button")).toBeNull();
  });

  it("filters activity by kind", () => {
    const onActivityKindChange = vi.fn();
    renderHistory(vi.fn(), onActivityKindChange);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "retraining" } });
    expect(onActivityKindChange).toHaveBeenCalledWith("retraining");
  });

  it("lists batches with headline, partial flag and label coverage", () => {
    const onSelectBatch = vi.fn();
    renderHistory(onSelectBatch);
    fireEvent.click(screen.getByRole("tab", { name: "Batches" }));
    expect(screen.getByText("CRITICAL DRIFT DETECTED")).toBeInTheDocument();
    expect(screen.getByText(/Batch 3 \| 6 features drifted \| Global PSI: 0.59/)).toBeInTheDocument();
    expect(screen.getByText(/Batch 1 \| No Drift Detected/)).toBeInTheDocument();
    expect(screen.getByText("Partial")).toBeInTheDocument();
    expect(screen.getAllByText(/500 events, 40 labelled/)).toHaveLength(3);
    fireEvent.click(screen.getByText(/Batch 2 \|/));
    expect(onSelectBatch).toHaveBeenCalledWith(2);
  });
});
