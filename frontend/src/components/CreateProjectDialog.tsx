import { useState, type FormEvent, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../lib/api";
import { SETTING_GROUPS } from "../lib/settingsFields";
import type { NumericSettingKey, ProjectWithKey, SystemStatus } from "../lib/types";
import { ErrorNote, Modal } from "./ui";

interface Props {
  system: SystemStatus;
  onClose: () => void;
  onCreated: (created: ProjectWithKey) => void;
}

type FileField = "reference_data" | "model" | "reference_predictions" | "training_script" | "requirements";
type JsonField = "type_overrides" | "training_parameters" | "user_provided_metrics";

const JSON_FIELDS: { key: JsonField; label: string; placeholder: string }[] = [
  { key: "type_overrides", label: "Feature type overrides", placeholder: '{"zip_code": "categorical"}' },
  { key: "training_parameters", label: "Training parameters (passed to train())", placeholder: '{"max_depth": 6}' },
  { key: "user_provided_metrics", label: "Your own model metrics (shown as user-provided)", placeholder: '{"accuracy": 0.86}' },
];

/** Parse an optional JSON-object textarea; throws a readable error for the form. */
function parseJsonObject(text: string, label: string): Record<string, unknown> | null {
  if (!text.trim()) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (error) {
    throw new Error(`${label}: invalid JSON (${(error as Error).message})`);
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error(`${label}: must be a JSON object`);
  return parsed as Record<string, unknown>;
}

function FileInput({ label, accept, hint, onChange }: { label: ReactNode; accept: string; hint: string; onChange: (file: File | null) => void }) {
  return (
    <label className="field">
      <span className="field-head">{label}</span>
      <input className="input" type="file" accept={accept} onChange={(event) => onChange(event.target.files?.[0] ?? null)} />
      <span className="field-hint">{hint}</span>
    </label>
  );
}

export default function CreateProjectDialog({ system, onClose, onCreated }: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [targetColumn, setTargetColumn] = useState("");
  const [primaryMetric, setPrimaryMetric] = useState(system.supported_metrics[0] ?? "accuracy");
  const [positiveLabel, setPositiveLabel] = useState("");
  const [files, setFiles] = useState<Partial<Record<FileField, File>>>({});
  const [retrainingEnabled, setRetrainingEnabled] = useState(false);
  const [settingOverrides, setSettingOverrides] = useState<Partial<Record<NumericSettingKey, string>>>({});
  const [jsonTexts, setJsonTexts] = useState<Record<JsonField, string>>({ type_overrides: "", training_parameters: "", user_provided_metrics: "" });
  const [formError, setFormError] = useState<string | null>(null);

  const setFile = (field: FileField) => (file: File | null) =>
    setFiles((current) => {
      const next = { ...current };
      if (file) next[field] = file;
      else delete next[field];
      return next;
    });
  const hasTrainingScript = files.training_script !== undefined;

  const createMutation = useMutation({ mutationFn: api.createProject, onSuccess: onCreated });

  const buildForm = (): FormData => {
    if (!files.reference_data) throw new Error("Choose the reference data CSV");
    if (files.model && !system.mlflow.enabled) throw new Error("Model uploads require the external MLflow integration");
    if (!files.model && !files.reference_predictions) throw new Error("Upload reference predictions for a monitoring-only project");
    if (hasTrainingScript && !files.model) throw new Error("A training script needs the current model as well (upload the model zip)");
    const settings: Record<string, number | boolean> = { retraining_enabled: retrainingEnabled && hasTrainingScript };
    for (const [key, text] of Object.entries(settingOverrides)) {
      if (!text?.trim()) continue;
      const value = Number(text);
      if (Number.isNaN(value)) throw new Error(`${key} must be a number`);
      settings[key] = value;
    }
    const form = new FormData();
    form.append("name", name.trim());
    form.append("description", description.trim());
    form.append("target_column", targetColumn.trim());
    form.append("primary_metric", primaryMetric);
    if (positiveLabel.trim()) form.append("positive_label", positiveLabel.trim());
    form.append("settings", JSON.stringify(settings));
    for (const field of JSON_FIELDS) {
      const parsed = parseJsonObject(jsonTexts[field.key], field.label);
      if (parsed) form.append(field.key, JSON.stringify(parsed));
    }
    for (const [field, file] of Object.entries(files)) form.append(field, file);
    return form;
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    try {
      setFormError(null);
      createMutation.mutate(buildForm());
    } catch (error) {
      setFormError((error as Error).message);
    }
  };

  return (
    <Modal title="New project" onClose={onClose}>
      <form className="create-form" onSubmit={submit}>
        <div className="form-grid">
          <label className="field">
            <span className="field-head">Name *</span>
            <input className="input" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} required />
          </label>
          <label className="field">
            <span className="field-head">Label column *</span>
            <input className="input" value={targetColumn} onChange={(event) => setTargetColumn(event.target.value)} required placeholder="e.g. income" />
          </label>
          <label className="field">
            <span className="field-head">Primary metric</span>
            <select className="select" value={primaryMetric} onChange={(event) => setPrimaryMetric(event.target.value)}>
              {system.supported_metrics.map((metric) => (
                <option key={metric} value={metric}>
                  {metric}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-head">Positive label</span>
            <input className="input" value={positiveLabel} onChange={(event) => setPositiveLabel(event.target.value)} placeholder="for precision/recall/f1" title="Needed for precision, recall or f1 on a two-class problem" />
          </label>
        </div>
        <label className="field">
          <span className="field-head">Description</span>
          <textarea className="input" rows={2} value={description} onChange={(event) => setDescription(event.target.value)} />
        </label>

        <h3 className="subsection">Files</h3>
        <div className="form-grid">
          <FileInput label="Reference data CSV *" accept=".csv,text/csv" hint="Must include the label column" onChange={setFile("reference_data")} />
          <FileInput label="Model (zip of MLflow model folder)" accept=".zip" hint={system.mlflow.enabled ? "Optional; enables generated predictions" : "Requires the external MLflow integration"} onChange={setFile("model")} />
          <FileInput
            label="Reference predictions CSV"
            accept=".csv,text/csv"
            hint="Required without a model; one 'prediction' column, same rows as the reference data"
            onChange={setFile("reference_predictions")}
          />
          <FileInput label="Training script (.py)" accept=".py" hint="Optional; defines train(training_data, target_column, parameters)" onChange={setFile("training_script")} />
          <FileInput label="Requirements (.txt)" accept=".txt" hint="Optional; packages the model and script need" onChange={setFile("requirements")} />
        </div>

        <label className="switch-row" title={hasTrainingScript ? undefined : "Retraining needs a training script"}>
          <span>
            Enable automatic retraining
            {!hasTrainingScript && <span className="field-hint"> (upload a training script first)</span>}
          </span>
          <span className="switch">
            <input
              type="checkbox"
              aria-label="Enable automatic retraining"
              checked={retrainingEnabled && hasTrainingScript}
              disabled={!hasTrainingScript}
              onChange={(event) => setRetrainingEnabled(event.target.checked)}
            />
            <span className="track" />
          </span>
        </label>

        <details className="advanced">
          <summary>Monitoring settings (optional overrides)</summary>
          {SETTING_GROUPS.map((group) => (
            <fieldset key={group.title}>
              <legend>{group.title}</legend>
              <div className="form-grid">
                {group.fields.map((field) => {
                  const limit = system.limits[field.key];
                  return (
                    <label className="field" key={field.key} title={field.hint}>
                      <span className="field-head">{field.label}</span>
                      <input
                        className="input"
                        type="number"
                        min={limit?.min}
                        max={limit?.max}
                        step={limit?.step}
                        placeholder={String(system.defaults[field.key])}
                        value={settingOverrides[field.key] ?? ""}
                        onChange={(event) => setSettingOverrides((current) => ({ ...current, [field.key]: event.target.value }))}
                      />
                    </label>
                  );
                })}
              </div>
            </fieldset>
          ))}
        </details>

        <details className="advanced">
          <summary>Advanced (JSON)</summary>
          {JSON_FIELDS.map((field) => (
            <label className="field" key={field.key}>
              <span className="field-head">{field.label}</span>
              <textarea
                className="input mono"
                rows={2}
                placeholder={field.placeholder}
                value={jsonTexts[field.key]}
                onChange={(event) => setJsonTexts((current) => ({ ...current, [field.key]: event.target.value }))}
              />
            </label>
          ))}
        </details>

        <ErrorNote error={formError ?? createMutation.error?.message} />
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-start" disabled={createMutation.isPending}>
            {createMutation.isPending ? "Uploading and validating…" : "Create project"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
