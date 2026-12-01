import { useEffect, useState } from "react";
import type { BatchDetail, Metrics } from "../lib/types";
import { SIGNAL_COLOR, fmt, fmtCount, fmtPercent, fmtTime, psiColor } from "../lib/format";
import Chart, { PALETTE } from "./Chart";
import DistributionPanel from "./DistributionPanel";
import FeatureTable from "./FeatureTable";
import { Card, Empty, Pill, Stat, StatRow, StatusText } from "./ui";

interface Props {
  batch?: BatchDetail;
  loading: boolean;
  following: boolean;
  onFollowLatest: () => void;
  resetKey: number;
  targetColumn: string;
}

function PsiBarChart({ batch }: { batch: BatchDetail }) {
  const rows = [...batch.features].sort((first, second) => second.psi - first.psi);
  const { psi, psi_warning } = batch.thresholds;
  const vline = (xValue: number, color: string) => ({
    type: "line", xref: "x", yref: "paper", x0: xValue, x1: xValue, y0: 0, y1: 1, line: { color, width: 1.5, dash: "dash" },
  });
  return (
    <Card title="Feature vs PSI">
      <Chart
        height={Math.max(300, rows.length * 28 + 70)}
        data={[
          {
            type: "bar",
            orientation: "h",
            y: rows.map((row) => row.feature),
            x: rows.map((row) => row.psi),
            marker: { color: rows.map((row) => psiColor(row.psi, psi_warning, psi)) },
            text: rows.map((row) => row.psi.toFixed(3)),
            textposition: "outside",
            cliponaxis: false,
            hovertemplate: "%{y}<br>PSI: %{x:.4f}<extra></extra>",
          },
        ]}
        layout={{
          hovermode: "closest",
          xaxis: { title: { text: "PSI" }, rangemode: "tozero" },
          yaxis: { autorange: "reversed", automargin: true },
          shapes: [vline(psi_warning, PALETTE.amber), vline(psi, PALETTE.red)],
          margin: { l: 110, r: 50, b: 44 },
          showlegend: false,
        }}
      />
      <div className="legend-row">
        <span><i style={{ background: SIGNAL_COLOR.healthy }} /> PSI &lt; {psi_warning.toFixed(2)}</span>
        <span><i style={{ background: SIGNAL_COLOR.warning }} /> {psi_warning.toFixed(2)} ≤ PSI &lt; {psi.toFixed(2)}</span>
        <span><i style={{ background: SIGNAL_COLOR.critical }} /> PSI ≥ {psi.toFixed(2)}</span>
      </div>
    </Card>
  );
}

function MetricValues({ metrics }: { metrics: Metrics }) {
  return (
    <>
      {Object.entries(metrics).map(([name, value]) => (
        <Stat key={name} label={name}>
          {fmt(value, 3)}
        </Stat>
      ))}
    </>
  );
}

function PerformanceCard({ batch }: { batch: BatchDetail }) {
  const { performance, labels } = batch;
  return (
    <>
      <Card title="Current labels for this batch">
        <StatRow>
          <Stat label="Labelled in batch">
            {fmtCount(labels.labelled)} / {fmtCount(labels.events)}{" "}
            <span className="muted small">({fmtPercent(labels.events ? labels.labelled / labels.events : null, 0)})</span>
          </Stat>
          {labels.metrics && <MetricValues metrics={labels.metrics} />}
        </StatRow>
        <p className="note">
          {labels.metrics
            ? "Batch metrics use the labels currently stored for this batch and may change after a label upload."
            : "No labels for this batch yet; batch-level metrics appear once labels are uploaded."}
        </p>
      </Card>
      <Card title="Performance snapshot at processing time">
        <p className="note">
          {performance.evaluated_at ? `Evaluated ${fmtTime(performance.evaluated_at)}` : "Evaluation time unavailable"} · model v{batch.model_version}.
          This rolling result uses labelled events across batches and does not change after later label uploads.
        </p>
        <StatRow>
          <Stat label="Status"><StatusText status={performance.status} /></Stat>
          <Stat label={performance.primary_metric}>{fmt(performance.value, 4)}</Stat>
          <Stat label="Baseline">{fmt(performance.baseline, 4)}</Stat>
          <Stat label="Drop">{performance.drop === null || performance.drop === undefined ? "—" : `${fmt(performance.drop * 100, 1)} pts`}</Stat>
          <Stat label="Labelled window">
            {fmtCount(performance.labelled_events)} <span className="muted small">(minimum {fmtCount(performance.min_labels)})</span>
          </Stat>
        </StatRow>
        {performance.reason && <p className="note">{performance.reason}</p>}
      </Card>
    </>
  );
}

export default function BatchMetrics({ batch, loading, following, onFollowLatest, resetKey, targetColumn }: Props) {
  const [userFeature, setUserFeature] = useState<string | null>(null);
  useEffect(() => setUserFeature(null), [resetKey]);

  if (!batch) return <Empty>{loading ? "Loading batch…" : "No batches yet. Batches are analysed once enough events arrive."}</Empty>;

  const featureNames = batch.features.map((feature) => feature.feature);
  const selectedFeatureName = userFeature && featureNames.includes(userFeature) ? userFeature : featureNames[0];
  const selectedDrift = batch.features.find((feature) => feature.feature === selectedFeatureName);
  const { data_drift: dataDrift, prediction_drift: predictionDrift } = batch;

  return (
    <div className="stack">
      <div className="batch-header">
        <h3>
          Batch-{batch.batch_number} <span className="sep">|</span> {fmtTime(batch.created_at)}
        </h3>
        <span className="note">
          {fmtCount(batch.n_events)} events · model v{batch.model_version}
        </span>
        {batch.is_partial && (
          <Pill tone="orange" title="The batch did not fill within the maximum wait time and was analysed early">
            Partial batch
          </Pill>
        )}
        <Pill tone={following ? "blue" : "orange"}>{following ? "Following latest" : "Selected batch"}</Pill>
        {!following && (
          <button className="btn btn-ghost btn-sm" onClick={onFollowLatest}>
            Follow latest
          </button>
        )}
      </div>

      <Card title="Overall Stats">
        <StatRow>
          <Stat label="Data drift"><StatusText status={batch.data_drift_status} /></Stat>
          <Stat label="Prediction drift"><StatusText status={batch.prediction_drift_status} /></Stat>
          <Stat label="Performance"><StatusText status={batch.performance_status} /></Stat>
          <Stat label="Action">{batch.action}</Stat>
          <Stat label="Event window">
            <span className="small">
              {fmtTime(batch.first_event_time)} → {fmtTime(batch.last_event_time)}
            </span>
          </Stat>
        </StatRow>
      </Card>

      <PerformanceCard batch={batch} />

      <h3 className="subsection">Data Drift</h3>
      <Card title="Data Drift Stats">
        <StatRow>
          <Stat label="Status"><StatusText status={dataDrift.status} /></Stat>
          <Stat label="Overall Drift Score">{fmt(dataDrift.overall_psi, 4)}</Stat>
          <Stat label="Drifted Features">
            {dataDrift.n_drifted} / {dataDrift.n_features} ({dataDrift.drifted_percent.toFixed(1)}%)
          </Stat>
        </StatRow>
      </Card>
      <PsiBarChart batch={batch} />
      <FeatureTable features={batch.features} thresholds={batch.thresholds} />

      <Card title="Feature Distribution Analysis">
        <label className="control inline">
          <span>Feature</span>
          <select className="select select-wide" value={selectedFeatureName} onChange={(event) => setUserFeature(event.target.value)}>
            {batch.features.map((feature, featureIndex) => (
              <option key={feature.feature} value={feature.feature}>
                {feature.feature} ({feature.type === "numerical" ? "num" : "cat"}) — PSI {feature.psi.toFixed(3)}
                {featureIndex === 0 ? " · highest drift" : ""}
              </option>
            ))}
          </select>
        </label>
        {selectedDrift && (
          <DistributionPanel
            key={selectedFeatureName}
            distribution={batch.distributions[selectedFeatureName]}
            stats={{
              psi: selectedDrift.psi,
              pValue: selectedDrift.p_value,
              drifted: selectedDrift.drifted,
              distributionShift: selectedDrift.js_divergence,
              meanShift: selectedDrift.mean_shift,
            }}
          />
        )}
      </Card>

      <h3 className="subsection">Prediction Drift</h3>
      <Card title="Prediction Drift Stats">
        <StatRow>
          <Stat label="Status"><StatusText status={predictionDrift.status} /></Stat>
          <Stat label="Overall Drift Score">{fmt(predictionDrift.psi, 4)}</Stat>
          <Stat label="p-value">{fmt(predictionDrift.p_value, 4)}</Stat>
        </StatRow>
      </Card>
      <Card title="Prediction Distribution Analysis">
        <p className="note">Target: {targetColumn} (predictions in this batch vs reference predictions)</p>
        <DistributionPanel
          distribution={predictionDrift.distribution}
          stats={{ psi: predictionDrift.psi, pValue: predictionDrift.p_value, drifted: predictionDrift.drifted, distributionShift: predictionDrift.js_divergence }}
        />
      </Card>
    </div>
  );
}
