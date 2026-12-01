import { useState } from "react";
import { signalColor } from "../lib/format";
import type { FeatureSeries, GlobalCharts as GlobalChartsData, Thresholds } from "../lib/types";
import Chart, { PALETTE, hLine, hLineLabel } from "./Chart";
import MultiSelect from "./MultiSelect";
import { Card, Empty } from "./ui";

const MAX_EXPLORER_FEATURES = 3;
const MODEL_METRICS: { key: string; label: string; color: string }[] = [
  { key: "accuracy", label: "Accuracy", color: PALETTE.green },
  { key: "precision", label: "Precision", color: "#86efac" },
  { key: "recall", label: "Recall", color: "#2dd4bf" },
  { key: "f1", label: "F1", color: "#a3e635" },
];

const batchAxis = (batches: number[]) => ({ title: { text: "Batch" }, dtick: batches.length > 20 ? undefined : 1 });

function thresholdDecorations(thresholds: Thresholds) {
  return {
    shapes: [hLine(thresholds.psi, PALETTE.red, "Threshold"), hLine(thresholds.psi_warning, PALETTE.amber, "Warning")],
    annotations: [
      hLineLabel(thresholds.psi, PALETTE.red, `Threshold ${thresholds.psi.toFixed(2)}`),
      hLineLabel(thresholds.psi_warning, PALETTE.amber, `Warning ${thresholds.psi_warning.toFixed(2)}`),
    ],
  };
}

/** Dashed vertical lines (with a "vN" label) at the first batch analysed with a new model version. */
function versionChangeMarkers(points: { batch: number; model_version: number }[]) {
  const changes = points.filter((point, pointIndex) => pointIndex > 0 && point.model_version !== points[pointIndex - 1].model_version);
  return {
    shapes: changes.map((point) => ({
      type: "line", xref: "x", yref: "paper", x0: point.batch - 0.5, x1: point.batch - 0.5, y0: 0, y1: 1,
      line: { color: PALETTE.blue, width: 1, dash: "dot" },
    })),
    annotations: changes.map((point) => ({
      xref: "x", yref: "paper", x: point.batch - 0.5, y: 1, yanchor: "bottom", text: `v${point.model_version}`, showarrow: false,
      font: { color: PALETTE.blue, size: 10 },
    })),
  };
}

function DataDriftChart({ charts }: { charts: GlobalChartsData }) {
  const points = charts.data_drift;
  const batches = points.map((point) => point.batch);
  const thresholdParts = thresholdDecorations(charts.thresholds);
  const versionParts = versionChangeMarkers(points);
  return (
    <Card title="Data Drift vs Batch">
      {points.length === 0 ? (
        <Empty>No batches analysed yet</Empty>
      ) : (
        <>
          <Chart
            data={[
              {
                x: batches,
                y: points.map((point) => point.value),
                type: "scatter",
                mode: "lines+markers",
                name: "Global PSI",
                line: { color: PALETTE.blue, width: 2.2 },
                marker: {
                  size: 8,
                  color: points.map((point) => signalColor(point.status)),
                  symbol: points.map((point) => (point.is_partial ? "circle-open" : "circle")),
                  line: { width: 2, color: points.map((point) => signalColor(point.status)) },
                },
                customdata: points.map((point) => [point.model_version, point.is_partial ? "partial" : "full", point.status]),
                hovertemplate: "PSI %{y:.4f}<br>v%{customdata[0]} · %{customdata[1]} batch · %{customdata[2]}<extra></extra>",
              },
            ]}
            layout={{
              xaxis: batchAxis(batches),
              yaxis: { title: { text: "Global PSI" }, rangemode: "tozero" },
              shapes: [...thresholdParts.shapes, ...versionParts.shapes],
              annotations: [...thresholdParts.annotations, ...versionParts.annotations],
              showlegend: false,
              margin: { t: 22 },
            }}
          />
          <p className="note">Marker colour = batch status; hollow markers are partial batches; dotted lines mark a new model version.</p>
        </>
      )}
    </Card>
  );
}

function PredictionDriftChart({ charts }: { charts: GlobalChartsData }) {
  const points = charts.prediction_drift;
  const batches = points.map((point) => point.batch);
  return (
    <Card title="Prediction Drift vs Batch">
      {points.length === 0 ? (
        <Empty>No batches analysed yet</Empty>
      ) : (
        <>
          <Chart
            data={[
              {
                x: batches,
                y: points.map((point) => point.value),
                type: "scatter",
                mode: "lines+markers",
                name: "Prediction PSI",
                line: { color: PALETTE.orange, width: 2.2 },
                marker: { size: 7, color: points.map((point) => signalColor(point.status)) },
              },
            ]}
            layout={{
              xaxis: batchAxis(batches),
              yaxis: { title: { text: "Prediction PSI" }, rangemode: "tozero" },
              ...thresholdDecorations(charts.thresholds),
              showlegend: false,
            }}
          />
          <p className="note">Informational: prediction drift alone never triggers retraining.</p>
        </>
      )}
    </Card>
  );
}

function PerformanceChart({ charts }: { charts: GlobalChartsData }) {
  // Evaluations without enough labels carry no value; plotting them would only add gaps.
  const points = charts.performance.filter((point) => point.value !== null);
  const batches = points.map((point) => point.batch);
  const { performance_warning_drop: warningDrop, performance_critical_drop: criticalDrop } = charts.thresholds;
  const shiftedBaseline = (drop: number) => points.map((point) => (point.baseline === null ? null : point.baseline - drop));
  const line = (name: string, values: (number | null)[], color: string, dash?: string) => ({
    x: batches, y: values, type: "scatter", mode: "lines", name, line: { color, width: dash ? 1.4 : 2, dash, shape: "hv" },
  });
  return (
    <Card title={`Performance over Time (${charts.primary_metric})`}>
      {points.length === 0 ? (
        <Empty>No measured performance yet (needs enough labelled events)</Empty>
      ) : (
        <Chart
          data={[
            {
              x: batches,
              y: points.map((point) => point.value),
              type: "scatter",
              mode: "lines+markers",
              name: charts.primary_metric,
              line: { color: PALETTE.green, width: 2.4 },
              marker: { size: 7, color: points.map((point) => signalColor(point.status)) },
              customdata: points.map((point) => [point.labelled_events, point.model_version]),
              hovertemplate: "%{y:.4f} (%{customdata[0]} labelled, v%{customdata[1]})<extra></extra>",
            },
            line("Baseline", points.map((point) => point.baseline), PALETTE.blue, "dot"),
            line(`Warning (−${warningDrop})`, shiftedBaseline(warningDrop), PALETTE.amber, "dash"),
            line(`Critical (−${criticalDrop})`, shiftedBaseline(criticalDrop), PALETTE.red, "dash"),
          ]}
          layout={{ xaxis: batchAxis(batches), yaxis: { title: { text: charts.primary_metric } }, legend: { y: -0.32 }, margin: { b: 70 } }}
        />
      )}
    </Card>
  );
}

function LabelCoverageChart({ charts }: { charts: GlobalChartsData }) {
  const points = charts.label_coverage;
  const batches = points.map((point) => point.batch);
  return (
    <Card title="Label Coverage per Batch">
      {points.length === 0 ? (
        <Empty>No batches analysed yet</Empty>
      ) : (
        <Chart
          data={[
            { x: batches, y: points.map((point) => point.events), type: "bar", name: "Events", marker: { color: "#334155" } },
            { x: batches, y: points.map((point) => point.labelled), type: "bar", name: "Labelled", marker: { color: PALETTE.blue } },
          ]}
          layout={{ barmode: "overlay", xaxis: batchAxis(batches), yaxis: { title: { text: "Events" }, rangemode: "tozero" } }}
        />
      )}
    </Card>
  );
}

function ModelVersionChart({ charts }: { charts: GlobalChartsData }) {
  const versions = charts.model_performance.filter((version) => Object.keys(version.metrics).length > 0);
  const tickLabels = versions.map((version) => `${version.label}<br><sub>${version.measured_on}</sub>`);
  return (
    <Card title="Model Performance by Version">
      {versions.length === 0 ? (
        <Empty>No measured model metrics yet</Empty>
      ) : (
        <>
          <Chart
            data={MODEL_METRICS.map((metric) => ({
              x: tickLabels,
              y: versions.map((version) => version.metrics[metric.key] ?? null),
              type: "bar",
              name: metric.label,
              marker: { color: metric.color },
              hovertemplate: `${metric.label}: %{y:.4f}<extra></extra>`,
            }))}
            layout={{ barmode: "group", xaxis: { type: "category" }, yaxis: { title: { text: "Score" }, range: [0, 1] }, margin: { b: 60 } }}
          />
          <p className="note">Uploaded versions are measured on the reference data, retrained versions on their retraining holdout.</p>
        </>
      )}
    </Card>
  );
}

function FeatureDriftExplorer({ featureSeries }: { featureSeries?: FeatureSeries }) {
  const [metric, setMetric] = useState<"psi" | "p_value">("psi");
  const features = featureSeries?.features ?? [];
  const [chosen, setChosen] = useState<string[] | null>(null);
  const selected = (chosen ?? features.slice(0, MAX_EXPLORER_FEATURES).map((feature) => feature.name)).filter((name) =>
    features.some((feature) => feature.name === name),
  );

  return (
    <Card title="Feature Drift Explorer">
      <div className="chart-controls">
        <label className="control">
          <span>Metric</span>
          <select className="select" value={metric} onChange={(event) => setMetric(event.target.value as "psi" | "p_value")}>
            <option value="psi">PSI</option>
            <option value="p_value">p-value</option>
          </select>
        </label>
        <div className="control grow">
          <span>Features</span>
          <MultiSelect
            options={features.map((feature) => ({ value: feature.name, label: `${feature.name} (${feature.type === "numerical" ? "num" : "cat"})` }))}
            selected={selected}
            max={MAX_EXPLORER_FEATURES}
            onChange={setChosen}
          />
        </div>
      </div>
      {!featureSeries || featureSeries.batches.length === 0 ? (
        <Empty>No batches analysed yet</Empty>
      ) : selected.length === 0 ? (
        <Empty>Select at least one feature</Empty>
      ) : (
        <Chart
          height={254}
          data={selected.map((name, featureIndex) => ({
            x: featureSeries.batches,
            y: featureSeries.series[name]?.[metric] ?? [],
            type: "scatter",
            mode: "lines+markers",
            name,
            connectgaps: false,
            line: { color: PALETTE.multi[featureIndex % PALETTE.multi.length], width: 2.2 },
            marker: { size: 4 },
          }))}
          layout={{
            xaxis: batchAxis(featureSeries.batches),
            yaxis: { title: { text: metric === "psi" ? "PSI" : "p-value" }, rangemode: "tozero" },
            shapes: metric === "psi" ? [hLine(featureSeries.thresholds.psi, PALETTE.red, "PSI threshold")] : [],
            legend: { y: -0.3 },
          }}
        />
      )}
    </Card>
  );
}

export default function GlobalCharts({ charts, featureSeries }: { charts?: GlobalChartsData; featureSeries?: FeatureSeries }) {
  if (!charts) return <Empty>Loading charts…</Empty>;
  return (
    <div className="grid-2x2">
      <DataDriftChart charts={charts} />
      <PredictionDriftChart charts={charts} />
      <PerformanceChart charts={charts} />
      <LabelCoverageChart charts={charts} />
      <ModelVersionChart charts={charts} />
      <FeatureDriftExplorer featureSeries={featureSeries} />
    </div>
  );
}
