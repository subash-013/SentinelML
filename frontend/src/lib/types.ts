export type SignalStatus = "unknown" | "healthy" | "warning" | "critical";
export type ProjectStatus = "draft" | "active" | "paused" | "failed" | "archived";
export type OverallStatus =
  | "Setting up"
  | "Paused"
  | "Failed"
  | "Archived"
  | "Waiting for data"
  | "No data"
  | "Healthy"
  | "Warning"
  | "Critical";
export type FeatureType = "numerical" | "categorical";
export type Metrics = Record<string, number | null>;

export interface Limit {
  min: number;
  max: number;
  step: number;
}

export interface ProjectSettings {
  batch_size: number;
  max_batch_wait_minutes: number;
  psi_threshold: number;
  psi_warning_threshold: number;
  ks_threshold: number;
  chi_threshold: number;
  severe_feature_ratio: number;
  min_labels_for_performance: number;
  performance_warning_drop: number;
  performance_critical_drop: number;
  cooldown_batches: number;
  min_improvement: number;
  retraining_enabled: boolean;
}

export type NumericSettingKey = Exclude<keyof ProjectSettings, "retraining_enabled">;

export interface FeatureSchemaEntry {
  name: string;
  type: FeatureType;
}

export interface Project {
  id: number;
  name: string;
  slug: string;
  description: string;
  status: ProjectStatus;
  status_reason: string | null;
  target_column: string;
  label_values: string[];
  positive_label: string | null;
  primary_metric: string;
  feature_schema: FeatureSchemaEntry[];
  settings: ProjectSettings;
  training_parameters: Record<string, unknown>;
  api_key_prefix: string;
  deployed_version: number | null;
  baseline_version: number | null;
  created_at: string;
  updated_at: string;
  has_model: boolean;
  has_training_script: boolean;
  mlflow: { model_name: string; model_url: string } | null;
}

export interface ProjectWithKey {
  project: Project;
  api_key: string;
}

export interface SystemStatus {
  username: string;
  capacity: { max_projects: number; counted_projects: number; monitoring_workers: number };
  scheduler: { workers: number; running: number[]; queued: number[] };
  sandbox: { available: boolean; detail: string };
  mlflow: { enabled: boolean; ready: boolean; error: string | null; ui_url: string };
  disk: { free_gb?: number; minimum_gb?: number; low?: boolean; error?: string };
  limits: Record<NumericSettingKey, Limit>;
  defaults: ProjectSettings;
  supported_metrics: string[];
  retention: { event_days: number; result_days: number; project_storage_cap_mb: number };
  retraining: { min_labelled_events: number; holdout_fraction: number };
}

export interface StorageUsage {
  used_bytes: number;
  cap_bytes: number;
  used_share: number;
  warning: boolean;
  full: boolean;
}

export interface EventCounts {
  stored: number;
  pending: number;
  skipped: number;
  last_received_at: string | null;
  received_total: number;
  duplicate_total: number;
  rejected_total: number;
}

export interface ProjectSchedulerState {
  job: string | null;
  queue_position: number | null;
  last_error: string | null;
}

export interface BatchSummary {
  batch_number: number;
  model_version: number;
  created_at: string;
  first_event_time: string | null;
  last_event_time: string | null;
  n_events: number;
  is_partial: boolean;
  data_drift_status: SignalStatus;
  prediction_drift_status: SignalStatus;
  performance_status: SignalStatus;
  global_psi: number;
  js_divergence: number;
  n_drifted: number;
  n_features: number;
  prediction_psi: number | null;
  prediction_p: number | null;
  action: string;
}

export interface BatchListItem extends BatchSummary {
  labelled: number;
}

export interface BatchList {
  total: number;
  items: BatchListItem[];
}

export interface PerformanceView {
  status: SignalStatus;
  primary_metric: string;
  value?: number | null;
  baseline?: number | null;
  drop?: number | null;
  standard_error?: number | null;
  labelled_events: number;
  min_labels: number;
  metrics?: Metrics;
  evaluated_at?: string | null;
  model_version?: number;
  consecutive_critical?: number;
  reason: string | null;
}

export type RetrainingStatus = "requested" | "waiting_for_labels" | "training" | "candidate_ready" | "rejected" | "failed";

export interface RetrainingRequest {
  id: number;
  project_id: number;
  trigger: string;
  trigger_batch: number;
  data_since_batch: number;
  model_version: number;
  status: RetrainingStatus;
  detail: string | null;
  labelled_events: number;
  candidate_version: number | null;
  sandbox_job_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary {
  production_data: { status: "waiting" | "stale" | "receiving"; last_received_at: string | null; stale_after_hours: number };
  project: Project;
  overall_status: OverallStatus;
  data_drift: { status: SignalStatus; n_drifted: number | null; n_features: number; global_psi: number | null };
  prediction_drift: { status: SignalStatus; psi: number | null };
  performance: PerformanceView;
  latest_batch: BatchSummary | null;
  batches: { total: number; drift_events: number; critical: number };
  events: EventCounts & { storage: StorageUsage };
  scheduler: ProjectSchedulerState;
  pending_approval: number | null;
  awaiting_deployment: number | null;
  retraining: RetrainingRequest | null;
}

export interface Thresholds {
  psi: number;
  psi_warning: number;
}

export interface ModelPerformancePoint {
  version: number;
  label: string;
  source: string;
  stage: string;
  deployment_status: string;
  metrics: Metrics;
  user_provided_metrics: Metrics;
  measured_on: string;
}

export interface GlobalCharts {
  thresholds: Thresholds & { performance_warning_drop: number; performance_critical_drop: number };
  data_drift: { batch: number; value: number; status: SignalStatus; model_version: number; is_partial: boolean }[];
  prediction_drift: { batch: number; value: number | null; status: SignalStatus }[];
  performance: {
    batch: number;
    value: number | null;
    baseline: number | null;
    status: SignalStatus;
    labelled_events: number;
    model_version: number;
  }[];
  label_coverage: { batch: number; events: number; labelled: number; accuracy: number | null }[];
  model_performance: ModelPerformancePoint[];
  primary_metric: string;
}

export interface FeatureSeries {
  batches: number[];
  features: FeatureSchemaEntry[];
  series: Record<string, { psi: (number | null)[]; p_value: (number | null)[] }>;
  thresholds: Thresholds;
}

export interface ImportanceRow {
  feature: string;
  type: FeatureType;
  importance_mean: number;
  importance_std: number;
  dropped: boolean;
}

export interface FeatureImportance {
  model_version: number | null;
  total_features: number;
  important_features: number;
  dropped_features: number;
  features: ImportanceRow[];
  available_versions: number[];
}

export interface FeatureDrift {
  feature: string;
  type: FeatureType;
  psi: number;
  p_value: number;
  js_divergence: number;
  reference_mean: number | null;
  current_mean: number | null;
  mean_shift: number | null;
  drifted: boolean;
  level: "stable" | "warning" | "severe";
}

export interface SummaryStats {
  mean: number | null;
  median: number | null;
  std: number | null;
  min: number | null;
  max: number | null;
}

export interface NumericalDistribution {
  type: "numerical";
  grid: number[];
  reference: number[];
  current: number[];
  summary: { reference: SummaryStats; current: SummaryStats };
}

export interface CategoricalDistribution {
  type: "categorical";
  categories: string[];
  reference_pct: number[];
  current_pct: number[];
  change_pct: number[];
}

export type Distribution = NumericalDistribution | CategoricalDistribution;

export interface BatchDetail extends BatchSummary {
  thresholds: Thresholds & { ks_pvalue: number; chi_pvalue: number; severe_feature_ratio: number };
  data_drift: {
    status: SignalStatus;
    overall_psi: number;
    js_divergence: number;
    n_drifted: number;
    n_features: number;
    drifted_percent: number;
    drifted_features: string[];
  };
  features: FeatureDrift[];
  distributions: Record<string, Distribution>;
  prediction_drift: {
    status: SignalStatus;
    psi: number;
    p_value: number;
    js_divergence: number;
    drifted: boolean;
    distribution: Distribution;
  };
  performance: Omit<PerformanceView, "model_version">;
  labels: { labelled: number; events: number; metrics: Metrics | null };
}

export interface ActivityItem {
  id: number;
  created_at: string;
  kind: string;
  severity: string;
  title: string;
  batch_number: number | null;
  details: Record<string, unknown>;
}

export interface CriticalAlert extends ActivityItem {
  project_id: number;
  project_name: string;
  viewed_at: string | null;
}

export interface CriticalAlertsPage {
  items: CriticalAlert[];
  total: number;
  unread: number;
}

export interface SlackStatus {
  configured: boolean;
  total: number;
  pending: number;
  failed: number;
  deliveries: {
    id: number;
    title: string;
    created_at: string;
    updated_at: string;
    status: "pending" | "delivered" | "failed";
    attempts: number;
    last_error: string | null;
    retryable: boolean;
  }[];
}

export interface Rejection {
  id: number;
  received_at: string;
  event_id: string | null;
  reason: string;
}

export interface TrafficView {
  start: string;
  end: string;
  last_received_at: string | null;
  receiving: boolean;
  points: { timestamp: string; events: number }[];
}

export interface IngestionView {
  events: EventCounts;
  producer_counts: { producer_id: string; stored_events: number; last_received_at: string | null }[];
  storage: StorageUsage;
  rejection_reasons: { reason: string; occurrences: number }[];
  recent_rejections: Rejection[];
  api_key_prefix: string;
  endpoint: string;
  max_events_per_request: number;
  retention_days: number;
  scheduler: ProjectSchedulerState;
  known_model_versions: number[];
}

export interface LabelProblem {
  event_id: string;
  label: string;
  problem: string;
}

export interface LabelOutcomeCounts {
  total_rows: number;
  matched: number;
  replaced: number;
  unknown_event: number;
  duplicate: number;
  conflicting: number;
  invalid_label: number;
  problems: LabelProblem[];
}

export interface LabelReport extends LabelOutcomeCounts {
  upload_id: number;
}

export interface LabelUpload extends LabelOutcomeCounts {
  id: number;
  uploaded_at: string;
  source: string;
  file_name: string | null;
}

export interface LabelsView {
  events: number;
  labelled: number;
  coverage: number | null;
  label_values: string[];
  uploads: LabelUpload[];
}

export type ModelStage = "candidate" | "production" | "archived" | "rejected";
export type ApprovalStatus = "not_required" | "pending" | "approved" | "declined" | "not_eligible";
export type DeploymentStatus = "not_deployed" | "awaiting" | "deployed" | "failed" | "replaced" | "rolled_back";

export interface ModelComparison {
  primary_metric: string;
  candidate: Metrics;
  current: Metrics;
  current_version: number;
  improvement: number;
  min_improvement: number;
  eligible: boolean;
  holdout_rows: number;
  training_rows: number;
}

export interface ModelVersion {
  version: number;
  source: string;
  stage: ModelStage;
  approval_status: ApprovalStatus;
  deployment_status: DeploymentStatus;
  deployment_detail: string | null;
  mlflow_run_id: string | null;
  metrics: Metrics;
  user_provided_metrics: Metrics;
  comparison: ModelComparison | null;
  retraining_request_id: number | null;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  deployed_at: string | null;
  mlflow_url: string | null;
  baseline: { row_count: number; predictions_source: string; metrics: Metrics } | null;
  is_deployed: boolean;
  is_baseline: boolean;
}

export interface ModelsView {
  mlflow: { model_name: string; model_url: string } | null;
  production_alias: number | null;
  deployed_version: number | null;
  versions: ModelVersion[];
  retraining_requests: RetrainingRequest[];
  retraining_enabled: boolean;
  sandbox: { available: boolean; detail: string };
}

