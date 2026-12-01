import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { AlertDestination } from "../lib/alerts";
import { readStored, writeStored } from "../lib/storage";
import type { ProjectWithKey, SystemStatus } from "../lib/types";
import ApiKeyDialog from "./ApiKeyDialog";
import CreateProjectDialog from "./CreateProjectDialog";
import NoProjects from "./NoProjects";
import ProjectDashboard from "./ProjectDashboard";
import Sidebar, { type ProjectSection } from "./Sidebar";
import { Empty, OverallStatusBadge } from "./ui";

const AUTO_REFRESH_KEY = "sentinelml.autoRefresh";
const SYSTEM_POLL_MS = 10_000;
/** A project that is still being set up is polled quickly so it turns active (or failed) promptly. */
const SETUP_POLL_MS = 3_000;

export interface AutoRefresh {
  enabled: boolean;
  intervalSeconds: number;
}

const DEFAULT_AUTO_REFRESH: AutoRefresh = { enabled: true, intervalSeconds: 5 };

export interface RevealedKey {
  projectId: number;
  projectName: string;
  apiKey: string;
}

export default function Workspace({ system, destination, onClearDestination }: {
  system?: SystemStatus;
  destination?: AlertDestination;
  onClearDestination?: () => void;
}) {
  const queryClient = useQueryClient();
  const backgroundPolling = { refetchInterval: SYSTEM_POLL_MS, refetchIntervalInBackground: true };
  const projectsQuery = useQuery({ queryKey: ["projects"], queryFn: api.projects, ...backgroundPolling });
  const [storedProjectId, setStoredProjectId] = useState<number | null>(destination?.projectId ?? null);
  const [section, setSection] = useState<ProjectSection>(destination ? destination.batchNumber === null ? "history" : "batch" : "overview");
  const mainRef = useRef<HTMLElement>(null);
  const [autoRefresh, setAutoRefresh] = useState<AutoRefresh>(() => ({ ...DEFAULT_AUTO_REFRESH, ...readStored(AUTO_REFRESH_KEY, {}) }));
  const [creating, setCreating] = useState(false);
  const [revealedKey, setRevealedKey] = useState<RevealedKey | null>(null);

  useEffect(() => writeStored(AUTO_REFRESH_KEY, autoRefresh), [autoRefresh]);
  useEffect(() => {
    if (!destination) return;
    setStoredProjectId(destination.projectId);
    setSection(destination.batchNumber === null ? "history" : "batch");
  }, [destination?.projectId, destination?.batchNumber, destination?.alertId]);

  const projects = projectsQuery.data ?? [];
  const selectedListEntry = projects.find((entry) => entry.project.id === storedProjectId);
  const projectId = storedProjectId;
  const selectProject = (newProjectId: number) => {
    setSection("overview");
    setStoredProjectId(newProjectId);
    onClearDestination?.();
  };
  const navigate = (next: ProjectSection) => {
    setSection(next);
    onClearDestination?.();
    if (mainRef.current) mainRef.current.scrollTop = 0;
  };

  const pollMs: number | false = autoRefresh.enabled ? autoRefresh.intervalSeconds * 1000 : false;
  const summaryQuery = useQuery({
    queryKey: ["project", projectId, "summary"],
    queryFn: () => api.summary(projectId as number),
    enabled: projectId !== null,
    refetchInterval: (query) => (query.state.data?.project.status === "draft" ? SETUP_POLL_MS : pollMs),
    refetchIntervalInBackground: true,
  });
  const slackQuery = useQuery({
    queryKey: ["project", projectId, "slack", 0],
    queryFn: () => api.slack(projectId as number),
    enabled: projectId !== null,
    refetchInterval: pollMs,
    refetchIntervalInBackground: true,
  });

  const canCreateProject = system ? system.capacity.counted_projects < system.capacity.max_projects : false;
  const summary = summaryQuery.data?.project.id === projectId ? summaryQuery.data : undefined;
  const project = summary?.project ?? selectedListEntry?.project;

  const onProjectCreated = (created: ProjectWithKey) => {
    setCreating(false);
    setRevealedKey({ projectId: created.project.id, projectName: created.project.name, apiKey: created.api_key });
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["system"] });
  };
  const onProjectDeleted = (deletedProjectId: number) => {
    queryClient.removeQueries({ queryKey: ["project", deletedProjectId] });
    setStoredProjectId(null);
    onClearDestination?.();
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["system"] });
  };

  const renderContent = () => {
    if (projectId === null && projectsQuery.isPending) return <Empty>Loading projects…</Empty>;
    if (projectId === null && projectsQuery.isError && projects.length === 0) return <Empty>Cannot load projects: {projectsQuery.error.message}</Empty>;
    if (projectId === null && projects.length === 0) {
      return <NoProjects canCreate={canCreateProject} onCreate={() => setCreating(true)} />;
    }
    if (projectId === null) {
      return (
        <section className="projects-page">
          <div className="page-heading">
            <div><p className="eyebrow">YOUR WORKSPACE</p><h2>Projects</h2><p>Select a project to open its dashboard.</p></div>
            <div className="page-actions">
              <span className="project-count">{projects.length} {projects.length === 1 ? "project" : "projects"}</span>
              <span className="tooltip-wrap" title={system ? canCreateProject ? undefined : "Project limit reached; archive or delete a project first" : "Loading system status"}>
                <button className="btn btn-start" onClick={() => setCreating(true)} disabled={!canCreateProject}>+ New project</button>
              </span>
            </div>
          </div>
          <div className="project-grid">
            {projects.map(({ project: item, overall_status, production_data }) => (
              <button className="project-tile" key={item.id} onClick={() => selectProject(item.id)}>
                <span className="tile-top"><span className="tile-icon" aria-hidden="true">◈</span><OverallStatusBadge status={overall_status} /></span>
                <strong>{item.name}</strong>
                <span className="tile-description">{item.description || "Monitor data, predictions, and model performance."}</span>
                <span className="tile-footer"><span>Project #{item.id} · {production_data.status === "receiving" ? "Receiving data" : production_data.status === "stale" ? "No recent data" : "Waiting for data"}</span><span aria-hidden="true">↗</span></span>
              </button>
            ))}
          </div>
        </section>
      );
    }
    if (!summary) {
      return <Empty>{summaryQuery.isError ? `Cannot load the project: ${summaryQuery.error.message}` : "Loading project…"}</Empty>;
    }
    return (
      <ProjectDashboard
        key={projectId}
        summary={summary}
        system={system}
        autoRefresh={autoRefresh}
        onAutoRefreshChange={setAutoRefresh}
        pollMs={pollMs}
        onApiKeyRevealed={setRevealedKey}
        onDeleted={onProjectDeleted}
        section={section}
        onNavigate={navigate}
        destination={destination?.projectId === projectId ? destination : undefined}
      />
    );
  };

  return (
    <>
      <div className="workspace-layout">
        {projectId !== null && <Sidebar key={projectId} project={project} active={section} onNavigate={navigate} failedDeliveries={slackQuery.data?.failed} />}
        <main ref={mainRef} className="main" key={`main-${projectId ?? "projects"}`} tabIndex={0} aria-label={projectId === null ? "Projects" : "Project dashboard"}>
          {projectId !== null && <button className="back-link" onClick={() => { setStoredProjectId(null); onClearDestination?.(); }}>← All projects</button>}
          {renderContent()}
        </main>
      </div>
      {creating && system && <CreateProjectDialog system={system} onClose={() => setCreating(false)} onCreated={onProjectCreated} />}
      {revealedKey && <ApiKeyDialog revealed={revealedKey} onClose={() => setRevealedKey(null)} />}
    </>
  );
}
