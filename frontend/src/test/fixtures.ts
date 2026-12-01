import type { ModelVersion, Project, ProjectSettings, ProjectSummary, SystemStatus, TrafficView } from "../lib/types";

export const traffic: TrafficView = {
  start: "2026-01-01T10:00:00Z",
  end: "2026-01-01T11:00:00Z",
  last_received_at: null,
  receiving: false,
  points: Array.from({ length: 60 }, (_, minute) => ({
    timestamp: new Date(Date.parse("2026-01-01T10:00:00Z") + minute * 60_000).toISOString(),
    events: 0,
  })),
};

export const settings: ProjectSettings = {
  batch_size: 500,
  max_batch_wait_minutes: 30,
  psi_threshold: 0.2,
  psi_warning_threshold: 0.1,
  ks_threshold: 0.05,
  chi_threshold: 0.05,
  severe_feature_ratio: 0.3,
  min_labels_for_performance: 500,
  performance_warning_drop: 0.03,
  performance_critical_drop: 0.05,
  cooldown_batches: 5,
  min_improvement: 0.005,
  retraining_enabled: false,
};

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 1,
    name: "Income model",
    slug: "income-model",
    description: "",
    status: "active",
    status_reason: null,
    target_column: "income",
    label_values: ["<=50K", ">50K"],
    positive_label: null,
    primary_metric: "accuracy",
    feature_schema: [
      { name: "age", type: "numerical" },
      { name: "education", type: "categorical" },
    ],
    settings,
    training_parameters: {},
    api_key_prefix: "sml_abc",
    deployed_version: 2,
    baseline_version: 2,
    created_at: "2026-05-18T12:00:00+00:00",
    updated_at: "2026-05-18T12:00:00+00:00",
    has_model: true,
    has_training_script: true,
    mlflow: { model_name: "sentinelml-income-model", model_url: "http://mlflow/#/models/sentinelml-income-model" },
    ...overrides,
  };
}

export function makeSummary(overrides: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    project: makeProject(),
    overall_status: "Healthy",
    production_data: { status: "waiting", last_received_at: null, stale_after_hours: 24 },
    data_drift: { status: "healthy", n_drifted: 0, n_features: 2, global_psi: 0.01 },
    prediction_drift: { status: "healthy", psi: 0.01 },
    performance: { status: "unknown", primary_metric: "accuracy", labelled_events: 0, min_labels: 500, reason: "no evaluation yet" },
    latest_batch: null,
    batches: { total: 0, drift_events: 0, critical: 0 },
    events: {
      stored: 0,
      pending: 0,
      skipped: 0,
      last_received_at: null,
      received_total: 0,
      duplicate_total: 0,
      rejected_total: 0,
      storage: { used_bytes: 0, cap_bytes: 1, used_share: 0, warning: false, full: false },
    },
    scheduler: { job: null, queue_position: null, last_error: null },
    pending_approval: null,
    awaiting_deployment: null,
    retraining: null,
    ...overrides,
  };
}

export function makeVersion(overrides: Partial<ModelVersion> = {}): ModelVersion {
  return {
    version: 1,
    source: "uploaded",
    stage: "production",
    approval_status: "not_required",
    deployment_status: "deployed",
    deployment_detail: null,
    mlflow_run_id: "run",
    metrics: { accuracy: 0.85 },
    user_provided_metrics: {},
    comparison: null,
    retraining_request_id: null,
    created_at: "2026-05-18T12:00:00+00:00",
    decided_at: null,
    decided_by: null,
    deployed_at: "2026-05-18T12:05:00+00:00",
    mlflow_url: "http://mlflow/#/models/m/versions/1",
    baseline: { row_count: 1000, predictions_source: "generated", metrics: { accuracy: 0.85 } },
    is_deployed: false,
    is_baseline: false,
    ...overrides,
  };
}

export const system: SystemStatus = {
  username: "admin",
  capacity: { max_projects: 5, counted_projects: 1, monitoring_workers: 5 },
  scheduler: { workers: 5, running: [], queued: [] },
  sandbox: { available: true, detail: "" },
  mlflow: { enabled: true, ready: true, error: null, ui_url: "http://mlflow" },
  disk: { free_gb: 50, minimum_gb: 2, low: false },
  limits: {
    batch_size: { min: 100, max: 5000, step: 50 },
    max_batch_wait_minutes: { min: 1, max: 1440, step: 1 },
    psi_threshold: { min: 0.05, max: 1, step: 0.01 },
    psi_warning_threshold: { min: 0.01, max: 1, step: 0.01 },
    ks_threshold: { min: 0.001, max: 0.2, step: 0.001 },
    chi_threshold: { min: 0.001, max: 0.2, step: 0.001 },
    severe_feature_ratio: { min: 0.05, max: 1, step: 0.05 },
    min_labels_for_performance: { min: 200, max: 10000, step: 50 },
    performance_warning_drop: { min: 0.005, max: 0.5, step: 0.005 },
    performance_critical_drop: { min: 0.01, max: 0.5, step: 0.005 },
    cooldown_batches: { min: 0, max: 100, step: 1 },
    min_improvement: { min: 0, max: 0.5, step: 0.005 },
  },
  defaults: settings,
  supported_metrics: ["accuracy", "precision", "recall", "f1"],
  retention: { event_days: 30, result_days: 365, project_storage_cap_mb: 500 },
  retraining: { min_labelled_events: 1000, holdout_fraction: 0.3 },
};
