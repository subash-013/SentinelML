import { useRef, useState, type FormEvent } from "react";
import { errorMessage } from "../lib/api";
import { fmtCount, fmtPercent, fmtTime } from "../lib/format";
import type { LabelOutcomeCounts, LabelReport, LabelsView } from "../lib/types";
import { Card, CopyButton, Empty, ErrorNote, Stat, StatRow } from "./ui";

interface Props {
  labels?: LabelsView;
  acceptsLabels: boolean;
  onUpload: (file: File, replace: boolean) => Promise<LabelReport>;
}

const OUTCOMES: { key: keyof Omit<LabelOutcomeCounts, "problems">; label: string; tone?: "good" | "bad" }[] = [
  { key: "total_rows", label: "Rows" },
  { key: "matched", label: "Matched", tone: "good" },
  { key: "replaced", label: "Replaced", tone: "good" },
  { key: "duplicate", label: "Duplicate" },
  { key: "unknown_event", label: "Unknown event", tone: "bad" },
  { key: "conflicting", label: "Conflicting", tone: "bad" },
  { key: "invalid_label", label: "Invalid label", tone: "bad" },
];

const toneColor = (tone: "good" | "bad" | undefined, count: number) =>
  count === 0 || !tone ? undefined : tone === "good" ? "#4ade80" : "#fca5a5";

function UploadReport({ report }: { report: LabelReport }) {
  return (
    <Card title={`Upload result (upload #${report.upload_id})`}>
      <StatRow>
        {OUTCOMES.map((outcome) => (
          <Stat key={outcome.key} label={outcome.label}>
            <span style={{ color: toneColor(outcome.tone, report[outcome.key]) }}>{fmtCount(report[outcome.key])}</span>
          </Stat>
        ))}
      </StatRow>
      {report.conflicting > 0 && <p className="note">Conflicting rows already have a different label; upload again with “Replace existing labels” to correct them.</p>}
      {report.problems.length > 0 && (
        <div className="table-scroll" style={{ maxHeight: 240, marginTop: 10 }}>
          <table className="table">
            <thead>
              <tr>
                <th>event_id</th>
                <th>Label</th>
                <th>Problem</th>
              </tr>
            </thead>
            <tbody>
              {report.problems.map((problem, problemIndex) => (
                <tr key={`${problem.event_id}-${problemIndex}`}>
                  <td className="cell-name" title={problem.event_id}>{problem.event_id || "(empty)"}</td>
                  <td>{problem.label}</td>
                  <td className="cell-wrap">{problem.problem}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export default function LabelsSection({ labels, acceptsLabels, onUpload }: Props) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [report, setReport] = useState<LabelReport | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      setReport(await onUpload(file, replace));
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (error) {
      setUploadError(errorMessage(error));
    } finally {
      setUploading(false);
    }
  };

  if (!labels) return <Empty>Loading labels…</Empty>;
  const exampleCsv = `event_id,correct_label\nevt-0001,${labels.label_values[0] ?? "label"}`;

  return (
    <div className="stack">
      <div className="grid-2x2">
        <Card title="Upload labels">
          <p className="small">
            A CSV with the columns <code>event_id</code> and <code>correct_label</code>. Each <code>event_id</code> must match a received event;
            labels must be one of: {labels.label_values.map((value) => <code key={value} className="label-value">{value}</code>)}
          </p>
          <div className="secret-row">
            <pre className="code-block">{exampleCsv}</pre>
            <CopyButton text={exampleCsv} />
          </div>
          {acceptsLabels ? (
            <form className="upload-form" onSubmit={submit}>
              <input
                ref={fileInputRef}
                className="input"
                type="file"
                accept=".csv,text/csv"
                aria-label="Label CSV file"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              <label className="checkbox-row">
                <input type="checkbox" checked={replace} onChange={(event) => setReplace(event.target.checked)} />
                Replace existing labels (corrections)
              </label>
              <button className="btn btn-start btn-sm" type="submit" disabled={!file || uploading}>
                {uploading ? "Uploading…" : "Upload labels"}
              </button>
            </form>
          ) : (
            <p className="note">Labels can only be uploaded to active or paused projects.</p>
          )}
          <ErrorNote error={uploadError} />
        </Card>
        <Card title="Coverage">
          <StatRow>
            <Stat label="Labelled events">
              {fmtCount(labels.labelled)} / {fmtCount(labels.events)}
            </Stat>
            <Stat label="Coverage">{fmtPercent(labels.coverage)}</Stat>
          </StatRow>
          <div className="progress" aria-label="Label coverage">
            <div className="progress-fill" style={{ width: `${Math.min(100, (labels.coverage ?? 0) * 100)}%` }} />
          </div>
          <p className="note">Performance is judged once enough recent events are labelled (see Project Metrics).</p>
        </Card>
      </div>

      {report && <UploadReport report={report} />}

      <Card title="Recent uploads">
        {labels.uploads.length === 0 ? (
          <Empty>No label uploads yet</Empty>
        ) : (
          <div className="table-scroll" style={{ maxHeight: 320 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Uploaded</th>
                  <th>Source</th>
                  <th>File</th>
                  {OUTCOMES.map((outcome) => (
                    <th key={outcome.key} className="num">
                      {outcome.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {labels.uploads.map((upload) => (
                  <tr key={upload.id}>
                    <td>{fmtTime(upload.uploaded_at)}</td>
                    <td>{upload.source}</td>
                    <td className="cell-name" title={upload.file_name ?? undefined}>{upload.file_name ?? "—"}</td>
                    {OUTCOMES.map((outcome) => (
                      <td key={outcome.key} className="num" style={{ color: toneColor(outcome.tone, upload[outcome.key]) }}>
                        {fmtCount(upload[outcome.key])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
