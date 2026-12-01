import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { ALERTS_QUERY_KEY, type AlertDestination } from "../lib/alerts";
import { fmtTime, humanize } from "../lib/format";
import type { ProjectSummary, SystemStatus } from "../lib/types";
import Banners from "./Banners";
import EditProjectDialog from "./EditProjectDialog";
import BatchMetrics from "./BatchMetrics";
import FeatureImportance from "./FeatureImportance";
import GlobalCharts from "./GlobalCharts";
import History from "./History";
import IngestionSection from "./IngestionSection";
import LabelsSection from "./LabelsSection";
import ModelsSection, { type ModelDecision } from "./ModelsSection";
import ProjectBar, { type ProjectAction } from "./ProjectBar";
import ProjectMetrics from "./ProjectMetrics";
import TrafficPanel from "./TrafficPanel";
import SlackSection from "./SlackSection";
import { PROJECT_SECTIONS, ProjectInfo, SettingsEditor, type ProjectSection } from "./Sidebar";
import type { AutoRefresh, RevealedKey } from "./Workspace";
import { Card, Empty, ErrorNote } from "./ui";

const ACTION_CONFIRMATION: Partial<Record<ProjectAction, (name: string) => string>> = {
  archive: (name) => `Archive "${name}"? Monitoring stops and the project no longer accepts events.`,
  delete: (name) => `Delete "${name}" permanently? All its events, batches and labels are removed. MLflow model versions are kept.`,
};

const DECISION_CONFIRMATION: Record<ModelDecision, (version: number) => string> = {
  approve: (version) => `Approve v${version}? The MLflow production alias moves to v${version}; your model service then deploys it.`,
  decline: (version) => `Decline v${version}? The current model stays in production.`,
  rollback: (version) => `Roll back to v${version}? The MLflow production alias moves back; your model service then reloads it.`,
};

interface Props {
  summary: ProjectSummary;
  system?: SystemStatus;
  autoRefresh: AutoRefresh;
  onAutoRefreshChange: (next: AutoRefresh) => void;
  pollMs: number | false;
  onApiKeyRevealed: (revealed: RevealedKey) => void;
  onDeleted: (projectId: number) => void;
  section: ProjectSection;
  onNavigate: (section: ProjectSection) => void;
  destination?: AlertDestination;
}

export default function ProjectDashboard({ summary, system, autoRefresh, onAutoRefreshChange, pollMs, onApiKeyRevealed, onDeleted, section, onNavigate, destination }: Props) {
  const queryClient = useQueryClient();
  const { project } = summary;
  const projectId = project.id;
  const [selectedBatch, setSelectedBatch] = useState<number | null>(destination?.batchNumber ?? null);
  const [resetKey, setResetKey] = useState(0);
  const [importanceVersion, setImportanceVersion] = useState<number | null>(null);
  const [activityKind, setActivityKind] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [visited, setVisited] = useState<Set<ProjectSection>>(new Set());
  useEffect(() => {
    setVisited((current) => current.has(section) ? current : new Set(current).add(section));
  }, [section]);
  useEffect(() => {
    if (destination?.batchNumber == null) return;
    setSelectedBatch(destination.batchNumber);
    setResetKey((current) => current + 1);
  }, [destination?.projectId, destination?.batchNumber, destination?.alertId]);

  // Keep polling in background tabs: a monitoring view is often left open behind other windows.
  const pollingOptions = { refetchInterval: pollMs, refetchIntervalInBackground: true, placeholderData: keepPreviousData };
  const projectQuery = <T,>(name: string, fetcher: () => Promise<T>, extraKey: unknown[] = []) => ({
    queryKey: ["project", projectId, name, ...extraKey],
    queryFn: fetcher,
    ...pollingOptions,
  });
  const chartsQuery = useQuery({ ...projectQuery("charts", () => api.globalCharts(projectId)), enabled: section === "charts" });
  const featureQuery = useQuery({ ...projectQuery("features", () => api.featureCharts(projectId)), enabled: section === "charts" });
  const importanceQuery = useQuery({ ...projectQuery("importance", () => api.importance(projectId, importanceVersion), [importanceVersion]), enabled: section === "importance" });
  const batchesQuery = useQuery({ ...projectQuery("batches", () => api.batches(projectId)), enabled: section === "history" });
  const activityQuery = useQuery({ ...projectQuery("activity", () => api.activity(projectId, activityKind), [activityKind]), enabled: section === "history" });
  const recentActivityQuery = useQuery({ ...projectQuery("activity", () => api.activity(projectId, null), [null]), enabled: section === "overview" });
  const modelsQuery = useQuery({ ...projectQuery("models", () => api.models(projectId)), enabled: section === "models" });
  const ingestionQuery = useQuery({ ...projectQuery("ingestion", () => api.ingestion(projectId)), enabled: section === "ingestion" });
  const labelsQuery = useQuery({ ...projectQuery("labels", () => api.labels(projectId)), enabled: section === "labels" });
  // Only ask for a batch once one exists (the summary tells us), so an empty project raises no 404.
  const batchNumber = selectedBatch ?? summary.latest_batch?.batch_number ?? null;
  const batchQuery = useQuery({
    ...projectQuery("batch", () => api.batch(projectId, batchNumber as number), [batchNumber]),
    enabled: section === "batch" && batchNumber !== null,
    retry: false,
  });
  const batchMismatch = batchQuery.isSuccess && !batchQuery.isPlaceholderData && batchQuery.data.batch_number !== batchNumber;
  const acknowledge = useMutation({
    mutationFn: (target: AlertDestination) => api.viewAlert(target.projectId, target.alertId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ALERTS_QUERY_KEY }),
  });
  const acknowledgedTarget = useRef<string | null>(null);
  const { mutate: markViewed } = acknowledge;
  useEffect(() => {
    if (!destination || destination.projectId !== projectId) return;
    const opened = destination.batchNumber === null
      ? section === "history" && activityQuery.isSuccess && !activityQuery.isPlaceholderData && batchesQuery.isSuccess && !batchesQuery.isPlaceholderData
      : section === "batch" && batchQuery.isSuccess && !batchQuery.isPlaceholderData && batchQuery.data.batch_number === destination.batchNumber;
    const key = `${destination.projectId}:${destination.alertId}`;
    if (!opened || acknowledgedTarget.current === key) return;
    acknowledgedTarget.current = key;
    markViewed(destination);
  }, [destination, projectId, section, batchQuery.isSuccess, batchQuery.isPlaceholderData, batchQuery.data,
    activityQuery.isSuccess, activityQuery.isPlaceholderData, batchesQuery.isSuccess, batchesQuery.isPlaceholderData, markViewed]);

  const refreshAll = () => queryClient.invalidateQueries({ queryKey: ["project", projectId] });

  // A status change (e.g. setup finished, paused, failed) changes what every section shows.
  const previousStatus = useRef(project.status);
  useEffect(() => {
    if (previousStatus.current !== project.status) {
      previousStatus.current = project.status;
      queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    }
  }, [project.status, projectId, queryClient]);

  const onMutationError = (error: unknown) => setActionError(errorMessage(error));
  const afterChange = () => {
    setActionError(null);
    refreshAll();
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["system"] });
  };

  const projectActionMutation = useMutation({
    mutationFn: (action: ProjectAction): Promise<unknown> => (action === "delete" ? api.deleteProject(projectId) : api.changeStatus(projectId, action)),
    onSuccess: (_result, action) => (action === "delete" ? onDeleted(projectId) : afterChange()),
    onError: onMutationError,
  });
  const decisionMutation = useMutation({
    mutationFn: ({ version, decision }: { version: number; decision: ModelDecision }) => api.modelDecision(projectId, version, decision),
    onSuccess: afterChange,
    onError: onMutationError,
  });
  const regenerateKeyMutation = useMutation({
    mutationFn: () => api.regenerateApiKey(projectId),
    onSuccess: (regenerated) => {
      afterChange();
      onApiKeyRevealed({ projectId: regenerated.project.id, projectName: regenerated.project.name, apiKey: regenerated.api_key });
    },
    onError: onMutationError,
  });

  const runProjectAction = (action: ProjectAction) => {
    const confirmation = ACTION_CONFIRMATION[action];
    if (confirmation && !window.confirm(confirmation(project.name))) return;
    projectActionMutation.mutate(action);
  };
  const decideModel = (version: number, decision: ModelDecision) => {
    if (window.confirm(DECISION_CONFIRMATION[decision](version))) decisionMutation.mutate({ version, decision });
  };
  const regenerateKey = () => {
    if (window.confirm("Regenerate the API key? The current key stops working immediately; update your model service with the new key.")) {
      regenerateKeyMutation.mutate();
    }
  };
  const uploadLabels = async (file: File, replace: boolean) => {
    const report = await api.uploadLabels(projectId, file, replace);
    refreshAll();
    return report;
  };

  const selectBatch = (newBatchNumber: number) => {
    setSelectedBatch(newBatchNumber);
    setResetKey((currentKey) => currentKey + 1);
    onNavigate("batch");
  };
  const followLatest = () => {
    setSelectedBatch(null);
    setResetKey((currentKey) => currentKey + 1);
    onNavigate("batch");
  };
  const currentSection = PROJECT_SECTIONS.find((item) => item.key === section)!;
  const criticalActivity = recentActivityQuery.data?.filter((item) => item.severity === "critical").slice(0, 5) ?? [];

  return (
    <>
      <ProjectBar
        summary={summary}
        system={system}
        busy={projectActionMutation.isPending}
        autoRefresh={autoRefresh}
        onAutoRefreshChange={onAutoRefreshChange}
        onAction={runProjectAction}
        onEdit={() => setEditing(true)}
        onRefresh={() => {
          refreshAll();
          queryClient.invalidateQueries({ queryKey: ["system"] });
        }}
      />
      <Banners
        summary={summary}
        system={system}
        actionError={actionError}
        onDismissActionError={() => setActionError(null)}
        onShowModels={() => onNavigate("models")}
      />
      {destination && acknowledge.isError && acknowledge.variables.projectId === destination.projectId && acknowledge.variables.alertId === destination.alertId &&
        <ErrorNote error={`Could not mark this alert viewed: ${errorMessage(acknowledge.error)}. Reopen the alert to retry.`} />}

      <div className="view-heading">
        <div><p className="eyebrow">PROJECT WORKSPACE</p><h1>{currentSection.label}</h1><p>{currentSection.description}</p></div>
      </div>
      {section === "overview" && <>
        <div className="overview-top-row">
          <ProjectMetrics summary={summary} />
          <TrafficPanel projectId={projectId} pollMs={pollMs} />
        </div>
        <Card title="Recent critical activity">
          <p className="note">Showing up to five critical entries from the latest 200 activity records. The alert bell includes all projects.</p>
          {recentActivityQuery.isError && <ErrorNote error={`Cannot load activity: ${errorMessage(recentActivityQuery.error)}`} />}
          {recentActivityQuery.isPending ? <Empty>Loading activity…</Empty> : recentActivityQuery.data && (
            criticalActivity.length === 0 ? <Empty>No critical activity in the latest records</Empty> :
              <ul className="overview-alerts">{criticalActivity.map((item) => <li key={item.id}>
                <span className="overview-alert-dot" aria-hidden="true" />
                <span><strong>{item.title}</strong><small>{fmtTime(item.created_at)} · {humanize(item.kind)}{item.batch_number !== null ? ` · Batch ${item.batch_number}` : ""}</small></span>
              </li>)}</ul>
          )}
          <button className="btn btn-ghost btn-sm" onClick={() => onNavigate("history")}>View history →</button>
        </Card>
      </>}
      {section === "charts" && <div className="stack">
        <ErrorNote error={chartsQuery.isError ? `Cannot load charts: ${errorMessage(chartsQuery.error)}` : featureQuery.isError ? `Cannot load feature charts: ${errorMessage(featureQuery.error)}` : null} />
        {(!chartsQuery.isError || chartsQuery.data) && (!featureQuery.isError || featureQuery.data) && <GlobalCharts charts={chartsQuery.data} featureSeries={featureQuery.data} />}
      </div>}
      {section === "importance" && <div className="stack">
        <ErrorNote error={importanceQuery.isError ? `Cannot load feature importance: ${errorMessage(importanceQuery.error)}` : null} />
        {(!importanceQuery.isError || importanceQuery.data) && <FeatureImportance importance={importanceQuery.data} hasModel={project.has_model} onVersionChange={setImportanceVersion} />}
      </div>}
      {section === "batch" && <div className="stack">
        <ErrorNote error={batchQuery.isError ? `Cannot load batch: ${errorMessage(batchQuery.error)}` :
          batchMismatch ? `Cannot load batch: received a different batch than the requested batch ${batchNumber}.` : null} />
        {!batchMismatch && (!batchQuery.isError || batchQuery.data) &&
        <BatchMetrics
          batch={batchNumber === null || batchQuery.isPlaceholderData ? undefined : batchQuery.data}
          loading={batchQuery.isLoading || batchQuery.isPlaceholderData}
          following={selectedBatch === null}
          onFollowLatest={followLatest}
          resetKey={resetKey}
          targetColumn={project.target_column}
        />}
      </div>}
      {section === "history" && <div className="stack">
        <ErrorNote error={activityQuery.isError ? `Cannot load activity: ${errorMessage(activityQuery.error)}` : null} />
        <ErrorNote error={batchesQuery.isError ? `Cannot load batches: ${errorMessage(batchesQuery.error)}` : null} />
        {(activityQuery.isPending || batchesQuery.isPending) ? <Empty>Loading history…</Empty> : activityQuery.data && batchesQuery.data &&
        <History
          activity={activityQuery.data ?? []}
          activityKind={activityKind}
          onActivityKindChange={setActivityKind}
          batches={batchesQuery.data?.items ?? []}
          selectedBatch={selectedBatch}
          onSelectBatch={selectBatch}
        />}
      </div>}
      {(visited.has("labels") || section === "labels") && <div hidden={section !== "labels"}>
        <ErrorNote error={labelsQuery.isError ? `Cannot load labels: ${errorMessage(labelsQuery.error)}` : null} />
        {(!labelsQuery.isError || labelsQuery.data) && <LabelsSection labels={labelsQuery.data} acceptsLabels={["active", "paused"].includes(project.status)} onUpload={uploadLabels} />}
      </div>}
      {section === "models" && <div className="stack">
        <ErrorNote error={modelsQuery.isError ? `Cannot load models: ${errorMessage(modelsQuery.error)}` : null} />
        {(!modelsQuery.isError || modelsQuery.data) && <ModelsSection models={modelsQuery.data} project={project} busy={decisionMutation.isPending} onDecision={decideModel} />}
      </div>}
      {section === "ingestion" && <div className="stack">
        <ErrorNote error={ingestionQuery.isError ? `Cannot load ingestion: ${errorMessage(ingestionQuery.error)}` : null} />
        {(!ingestionQuery.isError || ingestionQuery.data) && <IngestionSection ingestion={ingestionQuery.data} project={project} busy={regenerateKeyMutation.isPending} onRegenerateKey={regenerateKey} />}
      </div>}
      {(visited.has("notifications") || section === "notifications") && <div hidden={section !== "notifications"}>
        <SlackSection projectId={projectId} pollMs={pollMs} active={section === "notifications"} />
      </div>}
      <div hidden={section !== "settings"}>
        <div className="settings-layout">
          <Card title="Project details"><ProjectInfo project={project} /></Card>
          <Card title="Monitoring settings">
            {system ? <SettingsEditor key={`${project.id}:${JSON.stringify(project.settings)}`} project={project} system={system} /> : <p className="note">Loading limits…</p>}
          </Card>
        </div>
      </div>
      {editing && <EditProjectDialog project={project} onClose={() => setEditing(false)} />}
    </>
  );
}
