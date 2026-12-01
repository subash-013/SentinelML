import type {
  ActivityItem,
  BatchDetail,
  BatchList,
  CriticalAlertsPage,
  FeatureImportance,
  FeatureSeries,
  GlobalCharts,
  IngestionView,
  LabelReport,
  LabelsView,
  ModelVersion,
  ModelsView,
  Project,
  ProjectSettings,
  ProjectSummary,
  ProjectWithKey,
  SlackStatus,
  SystemStatus,
  TrafficView,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export const isUnauthorized = (error: unknown): boolean => error instanceof ApiError && error.status === 401;

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isMultipart = init.body instanceof FormData;
  const headers = isMultipart || init.body === undefined ? init.headers : { "Content-Type": "application/json", ...init.headers };
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...init, headers, credentials: "same-origin" });
  } catch {
    throw new ApiError("Cannot reach the SentinelML backend", 0);
  }
  if (!response.ok) {
    let detail = response.statusText || `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body?.detail !== undefined) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // Non-JSON error bodies (e.g. a proxy error page) keep the status text.
    }
    throw new ApiError(detail, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body instanceof FormData || body === undefined ? body : JSON.stringify(body) });

const projectPath = (projectId: number, suffix = "") => `/projects/${projectId}${suffix}`;

export const api = {
  me: () => request<{ username: string | null }>("/auth/me"),
  login: (username: string, password: string) => post<{ username: string }>("/auth/login", { username, password }),
  logout: () => post<{ signed_out: boolean }>("/auth/logout"),
  system: () => request<SystemStatus>("/system"),
  criticalAlerts: (offset: number) => request<CriticalAlertsPage>(`/alerts?limit=50&offset=${offset}`),
  viewAlert: (projectId: number, activityId: number) => post<{ viewed: boolean }>(`/alerts/${projectId}/${activityId}/viewed`),
  viewAllAlerts: () => post<{ viewed: boolean }>("/alerts/viewed"),

  projects: () => request<ProjectSummary[]>("/projects"),
  createProject: (form: FormData) => post<ProjectWithKey>("/projects", form),
  updateProject: (projectId: number, details: { name: string; description: string }) =>
    request<Project>(projectPath(projectId), { method: "PATCH", body: JSON.stringify(details) }),
  updateSettings: (projectId: number, changes: Partial<ProjectSettings>) =>
    request<Project>(projectPath(projectId, "/settings"), { method: "PATCH", body: JSON.stringify(changes) }),
  changeStatus: (projectId: number, action: "pause" | "resume" | "archive") => post<Project>(projectPath(projectId, `/${action}`)),
  deleteProject: (projectId: number) => request<void>(projectPath(projectId), { method: "DELETE" }),
  regenerateApiKey: (projectId: number) => post<ProjectWithKey>(projectPath(projectId, "/api-key")),
  slack: (projectId: number, offset = 0) => request<SlackStatus>(projectPath(projectId, `/slack?offset=${offset}`)),
  configureSlack: (projectId: number, webhookUrl: string) =>
    request<void>(projectPath(projectId, "/slack"), { method: "PUT", body: JSON.stringify({ webhook_url: webhookUrl }) }),
  disableSlack: (projectId: number) => request<void>(projectPath(projectId, "/slack"), { method: "DELETE" }),
  testSlack: (projectId: number) => post<void>(projectPath(projectId, "/slack/test")),
  retrySlack: (projectId: number, deliveryId: number) =>
    post<void>(projectPath(projectId, `/slack/deliveries/${deliveryId}/retry`)),

  summary: (projectId: number) => request<ProjectSummary>(projectPath(projectId, "/summary")),
  traffic: (projectId: number) => request<TrafficView>(projectPath(projectId, "/traffic")),
  globalCharts: (projectId: number) => request<GlobalCharts>(projectPath(projectId, "/charts/global?limit=300")),
  featureCharts: (projectId: number) => request<FeatureSeries>(projectPath(projectId, "/charts/features?limit=300")),
  importance: (projectId: number, version: number | null) =>
    request<FeatureImportance>(projectPath(projectId, `/feature-importance${version ? `?version=${version}` : ""}`)),
  batches: (projectId: number) => request<BatchList>(projectPath(projectId, "/batches?limit=300")),
  batch: (projectId: number, batchNumber: number) => request<BatchDetail>(projectPath(projectId, `/batches/${batchNumber}`)),
  activity: (projectId: number, kind: string | null) =>
    request<ActivityItem[]>(projectPath(projectId, `/activity?limit=200${kind ? `&kind=${encodeURIComponent(kind)}` : ""}`)),
  ingestion: (projectId: number) => request<IngestionView>(projectPath(projectId, "/ingestion")),
  labels: (projectId: number) => request<LabelsView>(projectPath(projectId, "/labels")),
  uploadLabels: (projectId: number, file: File, replace: boolean) => {
    const form = new FormData();
    form.append("file", file);
    form.append("replace", String(replace));
    return post<LabelReport>(projectPath(projectId, "/labels"), form);
  },
  models: (projectId: number) => request<ModelsView>(projectPath(projectId, "/models")),
  modelDecision: (projectId: number, version: number, decision: "approve" | "decline" | "rollback") =>
    post<ModelVersion>(projectPath(projectId, `/models/${version}/${decision}`)),

};
