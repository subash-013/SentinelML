import type { FeatureImportance as FeatureImportanceResponse } from "../lib/types";
import { fmt } from "../lib/format";
import { Card, Empty } from "./ui";

interface Props {
  importance?: FeatureImportanceResponse;
  hasModel: boolean;
  onVersionChange: (version: number) => void;
}

export default function FeatureImportance({ importance, hasModel, onVersionChange }: Props) {
  if (!importance) return <Empty>Loading feature importance…</Empty>;
  const versions = importance.available_versions;
  const versionSelector = versions.length > 0 && (
    <label className="control inline">
      <span>Model version</span>
      <select className="select" value={importance.model_version ?? ""} onChange={(event) => onVersionChange(Number(event.target.value))}>
        {importance.model_version !== null && !versions.includes(importance.model_version) && (
          <option value={importance.model_version}>v{importance.model_version} (not computed)</option>
        )}
        {versions.map((version) => (
          <option key={version} value={version}>
            v{version}
          </option>
        ))}
      </select>
    </label>
  );
  if (importance.features.length === 0) {
    return (
      <>
        {versionSelector}
        <Empty>
          {hasModel
            ? "No feature importance for this version yet; it is computed in the sandbox when the model is prepared."
            : "Feature importance needs an uploaded model; this project only monitors data and predictions."}
        </Empty>
      </>
    );
  }
  return (
    <>
      {versionSelector}
      <div className="metrics-row compact">
        <div className="metric">
          <div className="metric-label">Total Features</div>
          <div className="metric-value">{importance.total_features}</div>
        </div>
        <div className="metric">
          <div className="metric-label">Important Features</div>
          <div className="metric-value" style={{ color: "#38bdf8" }}>{importance.important_features}</div>
        </div>
        <div className="metric">
          <div className="metric-label">Low Importance Features</div>
          <div className="metric-value" style={{ color: "#fb923c" }}>{importance.dropped_features}</div>
        </div>
      </div>
      <Card>
        <div className="table-scroll" style={{ maxHeight: 360 }}>
          <table className="table">
            <thead>
              <tr>
                <th>Feature</th>
                <th className="num">Importance Mean</th>
                <th className="num">Importance Std</th>
                <th>Low Importance</th>
              </tr>
            </thead>
            <tbody>
              {importance.features.map((feature) => (
                <tr key={feature.feature} className={feature.dropped ? "row-dropped" : "row-important"}>
                  <td className="cell-name" title={feature.feature}>{feature.feature}</td>
                  <td className="num">{fmt(feature.importance_mean, 4)}</td>
                  <td className="num">{fmt(feature.importance_std, 5)}</td>
                  <td>
                    <span className={`pill ${feature.dropped ? "pill-orange" : "pill-blue"}`}>{feature.dropped ? "True" : "False"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="note">
          Permutation importance of v{importance.model_version} is the metric drop when a feature is shuffled.
          Features below 0.001 are classified as low importance; they are not removed from the model.
        </p>
      </Card>
    </>
  );
}
