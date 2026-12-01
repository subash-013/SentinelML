import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fmt } from "../lib/format";
import { SETTING_GROUPS, stepDecimals } from "../lib/settingsFields";
import type { NumericSettingKey, Project, ProjectSettings, SystemStatus } from "../lib/types";
import { ErrorNote } from "./ui";

export type ProjectSection = "overview" | "charts" | "importance" | "batch" | "history" | "labels" | "models" | "ingestion" | "notifications" | "settings";

export const PROJECT_SECTIONS: { key: ProjectSection; label: string; icon: string; description: string }[] = [
  { key: "overview", label: "Overview", icon: "◫", description: "A snapshot of your project’s health and recent critical activity." },
  { key: "charts", label: "Global charts", icon: "⌁", description: "Explore trends across your monitoring batches." },
  { key: "importance", label: "Feature importance", icon: "▥", description: "Understand how features contribute to model predictions." },
  { key: "batch", label: "Batch metrics", icon: "▦", description: "Inspect drift, distributions, and performance for a batch." },
  { key: "history", label: "History", icon: "◷", description: "Review project activity and previously analysed batches." },
  { key: "labels", label: "Labels", icon: "◇", description: "Upload ground truth and review label coverage." },
  { key: "models", label: "Models", icon: "⬡", description: "Review model versions, retraining, and deployment decisions." },
  { key: "ingestion", label: "Ingestion", icon: "⇥", description: "Inspect incoming events and connect your model service." },
  { key: "notifications", label: "Slack notifications", icon: "◉", description: "Configure this project’s channel and review deliveries." },
  { key: "settings", label: "Project settings", icon: "⚙", description: "Review project details and adjust monitoring settings." },
];

export function ProjectInfo({ project }: { project: Project }) {
  const numerical = project.feature_schema.filter((feature) => feature.type === "numerical").length;
  return (
    <fieldset>
      <legend>Project</legend>
      <dl className="info-list">
        <dt>Label column</dt>
        <dd>{project.target_column}</dd>
        <dt>Labels</dt>
        <dd>{project.label_values.join(", ")}</dd>
        <dt>Primary metric</dt>
        <dd>{project.primary_metric}</dd>
        <dt>Positive label</dt>
        <dd>{project.positive_label ?? "— (macro average)"}</dd>
        <dt>Features</dt>
        <dd>
          {project.feature_schema.length} ({numerical} num, {project.feature_schema.length - numerical} cat)
        </dd>
        <dt>Model</dt>
        <dd>{project.has_model ? "Uploaded MLflow model" : "Monitoring only"}</dd>
        <dt>Training script</dt>
        <dd>{project.has_training_script ? "Yes" : "No"}</dd>
      </dl>
    </fieldset>
  );
}

/** Edits a project's settings locally and sends only the changed keys. */
export function SettingsEditor({ project, system }: { project: Project; system: SystemStatus }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<ProjectSettings>(project.settings);
  const changedKeys = (Object.keys(draft) as (keyof ProjectSettings)[]).filter((key) => draft[key] !== project.settings[key]);
  const saveMutation = useMutation({
    mutationFn: () => api.updateSettings(project.id, Object.fromEntries(changedKeys.map((key) => [key, draft[key]]))),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project", project.id] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
  });
  const setNumber = (key: NumericSettingKey, text: string) => setDraft((current) => ({ ...current, [key]: text === "" ? Number.NaN : Number(text) }));
  const invalidKeys = changedKeys.filter((key) => key !== "retraining_enabled" && Number.isNaN(draft[key]));

  return (
    <form
      className="settings-editor"
      onSubmit={(event) => {
        event.preventDefault();
        saveMutation.mutate();
      }}
    >
      <fieldset>
        <legend>Retraining</legend>
        <label className="switch-row" title={project.has_training_script ? undefined : "This project has no training script"}>
          <span>Automatic retraining</span>
          <span className="switch">
            <input
              type="checkbox"
              aria-label="Automatic retraining"
              checked={draft.retraining_enabled}
              disabled={!project.has_training_script}
              onChange={(event) => setDraft((current) => ({ ...current, retraining_enabled: event.target.checked }))}
            />
            <span className="track" />
          </span>
        </label>
        {!project.has_training_script && <p className="field-hint">Needs a training script, which can only be uploaded when the project is created.</p>}
      </fieldset>
      {SETTING_GROUPS.map((group) => (
        <fieldset key={group.title}>
          <legend>{group.title}</legend>
          {group.fields.map((field) => {
            const limit = system.limits[field.key];
            const value = draft[field.key];
            return (
              <label className="field" key={field.key} title={field.hint}>
                <span className="field-head">
                  <span>{field.label}</span>
                  {draft[field.key] !== project.settings[field.key] && <span className="field-previous">was {project.settings[field.key]}</span>}
                </span>
                <input
                  className="input"
                  type="number"
                  min={limit?.min}
                  max={limit?.max}
                  step={limit?.step}
                  value={Number.isNaN(value) ? "" : value}
                  onChange={(event) => setNumber(field.key, event.target.value)}
                />
                {limit && (
                  <span className="field-hint">
                    {fmt(limit.min, stepDecimals(limit.step))} – {fmt(limit.max, stepDecimals(limit.step))}
                  </span>
                )}
              </label>
            );
          })}
        </fieldset>
      ))}
      <ErrorNote error={invalidKeys.length > 0 ? `Enter a value for ${invalidKeys.join(", ")}` : saveMutation.error?.message} />
      <div className="sidebar-actions">
        <button type="button" className="btn btn-ghost btn-sm" disabled={changedKeys.length === 0} onClick={() => setDraft(project.settings)}>
          Reset
        </button>
        <button type="submit" className="btn btn-start btn-sm" disabled={changedKeys.length === 0 || invalidKeys.length > 0 || saveMutation.isPending}>
          {saveMutation.isPending ? "Saving…" : `Save${changedKeys.length ? ` (${changedKeys.length})` : ""}`}
        </button>
      </div>
    </form>
  );
}

export default function Sidebar({ project, active, onNavigate, failedDeliveries }: {
  project?: Project;
  active: ProjectSection;
  onNavigate: (section: ProjectSection) => void;
  failedDeliveries?: number;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const navigationRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const revealActive = () => {
      const navigation = navigationRef.current;
      const item = navigation?.querySelector<HTMLElement>('[aria-current="page"]');
      if (!navigation || !item) return;
      const bounds = navigation.getBoundingClientRect();
      const itemBounds = item.getBoundingClientRect();
      if (itemBounds.left < bounds.left) navigation.scrollLeft -= bounds.left - itemBounds.left;
      else if (itemBounds.right > bounds.right) navigation.scrollLeft += itemBounds.right - bounds.right;
      if (itemBounds.top < bounds.top) navigation.scrollTop -= bounds.top - itemBounds.top;
      else if (itemBounds.bottom > bounds.bottom) navigation.scrollTop += itemBounds.bottom - bounds.bottom;
    };
    revealActive();
    window.addEventListener("resize", revealActive);
    return () => window.removeEventListener("resize", revealActive);
  }, [active, collapsed]);
  return (
    <aside className={`sidebar ${collapsed ? "collapsed" : ""}`}>
      <div className="sidebar-top">
        {!collapsed && <div className="sidebar-project"><span className="sidebar-label">PROJECT</span><strong title={project?.name}>{project?.name ?? "Loading…"}</strong></div>}
        <button
          className="icon-btn"
          onClick={() => setCollapsed((wasCollapsed) => !wasCollapsed)}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? "»" : "«"}
        </button>
      </div>
      <nav ref={navigationRef} className="project-nav" aria-label="Project navigation">
        {!collapsed && <div className="project-nav-heading">WORKSPACE</div>}
        <div className="project-nav-items">
          {PROJECT_SECTIONS.map((section) => (
            <button key={section.key} className={`project-nav-item ${active === section.key ? "active" : ""}`}
              onClick={() => onNavigate(section.key)} aria-current={active === section.key ? "page" : undefined}
              aria-label={section.key === "notifications" && failedDeliveries ? `${section.label}, ${failedDeliveries} failed` : section.label}
              title={section.label}>
              <span className="project-nav-icon" aria-hidden="true">{section.icon}</span>
              {!collapsed && <span className="project-nav-label">{section.label}</span>}
              {section.key === "notifications" && !!failedDeliveries && <span className="nav-count" aria-hidden="true">{failedDeliveries > 99 ? "99+" : failedDeliveries}</span>}
            </button>
          ))}
        </div>
      </nav>
    </aside>
  );
}
