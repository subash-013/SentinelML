import { render, screen, within } from "@testing-library/react";
import type { BatchDetail } from "../lib/types";
import { fmtTime } from "../lib/format";
import BatchMetrics from "./BatchMetrics";

vi.mock("./Chart", () => ({ default: () => null, PALETTE: { amber: "", red: "", blue: "", orange: "" } }));

const evaluatedAt = "2026-01-01T10:00:00+00:00";
const batch: BatchDetail = {
  batch_number: 11, model_version: 1, created_at: evaluatedAt, first_event_time: evaluatedAt, last_event_time: evaluatedAt,
  n_events: 274, is_partial: true, data_drift_status: "healthy", prediction_drift_status: "healthy",
  performance_status: "warning", global_psi: 0.01, js_divergence: 0.01, n_drifted: 0, n_features: 0,
  prediction_psi: 0.01, prediction_p: 0.5, action: "None",
  thresholds: { psi: 0.2, psi_warning: 0.1, ks_pvalue: 0.05, chi_pvalue: 0.05, severe_feature_ratio: 0.2 },
  data_drift: { status: "healthy", overall_psi: 0.01, js_divergence: 0.01, n_drifted: 0, n_features: 0, drifted_percent: 0, drifted_features: [] },
  features: [], distributions: {},
  prediction_drift: {
    status: "healthy", psi: 0.01, p_value: 0.5, js_divergence: 0.01, drifted: false,
    distribution: { type: "categorical", categories: [], reference_pct: [], current_pct: [], change_pct: [] },
  },
  performance: {
    status: "warning", primary_metric: "accuracy", value: 0.8093, baseline: 0.8568, drop: 0.0475,
    labelled_events: 2900, min_labels: 500, evaluated_at: evaluatedAt, reason: null,
  },
  labels: { labelled: 0, events: 274, metrics: null },
};

const props = { loading: false, following: true, onFollowLatest: () => {}, resetKey: 0, targetColumn: "income" };

it("keeps live batch labels separate from the historical performance snapshot", () => {
  const { rerender } = render(<BatchMetrics batch={batch} {...props} />);
  const labels = screen.getByText("Current labels for this batch").closest<HTMLElement>(".card")!;
  const snapshot = screen.getByText("Performance snapshot at processing time").closest<HTMLElement>(".card")!;
  expect(within(labels).getByText(/0 \/ 274/)).toBeInTheDocument();
  expect(within(snapshot).getByText(`Evaluated ${fmtTime(evaluatedAt)} · model v1. This rolling result uses labelled events across batches and does not change after later label uploads.`)).toBeInTheDocument();
  expect(within(snapshot).getByText("0.8093")).toBeInTheDocument();
  expect(within(snapshot).getByText("2,900", { exact: false })).toHaveTextContent("minimum 500");

  rerender(<BatchMetrics batch={{ ...batch, labels: { labelled: 2, events: 274, metrics: { accuracy: 1 } } }} {...props} />);
  expect(within(labels).getByText(/2 \/ 274/)).toBeInTheDocument();
  expect(within(labels).getByText("1.000")).toBeInTheDocument();
  expect(within(snapshot).getByText("0.8093")).toBeInTheDocument();
});

it("does not invent an evaluation time if the stored evaluation is unavailable", () => {
  render(<BatchMetrics batch={{ ...batch, performance: { ...batch.performance, evaluated_at: null } }} {...props} />);
  expect(screen.getByText(/Evaluation time unavailable/)).toBeInTheDocument();
});
