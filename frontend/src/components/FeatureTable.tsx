import { useMemo, useState } from "react";
import type { FeatureDrift } from "../lib/types";
import { fmt, fmtMeanShiftPercent, fmtP, fmtSigned, psiColor } from "../lib/format";
import { Card, Dot } from "./ui";

type SortKey = "feature" | "psi" | "p_value" | "drifted";

interface Props {
  features: FeatureDrift[];
  thresholds: { psi: number; psi_warning: number };
}

export default function FeatureTable({ features, thresholds }: Props) {
  const [typeFilter, setTypeFilter] = useState<"all" | "numerical" | "categorical">("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "drifted" | "not_drifted">("all");
  const [sortKey, setSortKey] = useState<SortKey>("psi");
  const [ascending, setAscending] = useState(false);

  const rows = useMemo(() => {
    const filtered = features.filter(
      (feature) =>
        (typeFilter === "all" || feature.type === typeFilter) &&
        (statusFilter === "all" || (statusFilter === "drifted" ? feature.drifted : !feature.drifted)),
    );
    const direction = ascending ? 1 : -1;
    return [...filtered].sort((first, second) => {
      const firstValue = sortKey === "feature" ? first.feature : sortKey === "drifted" ? Number(first.drifted) : first[sortKey];
      const secondValue = sortKey === "feature" ? second.feature : sortKey === "drifted" ? Number(second.drifted) : second[sortKey];
      return firstValue < secondValue ? -direction : firstValue > secondValue ? direction : 0;
    });
  }, [features, typeFilter, statusFilter, sortKey, ascending]);

  const sortBy = (key: SortKey) => {
    if (key === sortKey) setAscending((wasAscending) => !wasAscending);
    else {
      setSortKey(key);
      setAscending(key === "p_value" || key === "feature");
    }
  };
  const arrow = (key: SortKey) => (key === sortKey ? (ascending ? " ▲" : " ▼") : "");
  const sortableHeader = (key: SortKey, label: string, numeric = false) => (
    <th className={`sortable ${numeric ? "num" : ""}`} onClick={() => sortBy(key)} aria-sort={key === sortKey ? (ascending ? "ascending" : "descending") : "none"}>
      {label}
      {arrow(key)}
    </th>
  );

  return (
    <Card title="Feature Details">
      <div className="table-filters">
        <label className="control">
          <span>Type</span>
          <select className="select" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value as typeof typeFilter)}>
            <option value="all">All</option>
            <option value="numerical">Numerical</option>
            <option value="categorical">Categorical</option>
          </select>
        </label>
        <label className="control">
          <span>Drift Status</span>
          <select className="select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as typeof statusFilter)}>
            <option value="all">All</option>
            <option value="drifted">Drifted</option>
            <option value="not_drifted">Not Drifted</option>
          </select>
        </label>
        <span className="note">{rows.length} of {features.length} features</span>
      </div>
      <div className="table-scroll" style={{ maxHeight: 420 }}>
        <table className="table">
          <thead>
            <tr>
              {sortableHeader("feature", "Feature")}
              <th>Type</th>
              {sortableHeader("psi", "PSI", true)}
              {sortableHeader("p_value", "KS / Chi p-value", true)}
              <th className="num">Reference Mean</th>
              <th className="num">Current Mean</th>
              <th className="num">Mean Shift (absolute)</th>
              <th className="num">Mean Shift (%)</th>
              {sortableHeader("drifted", "Drift Status")}
            </tr>
          </thead>
          <tbody>
            {rows.map((feature) => (
              <tr key={feature.feature}>
                <td className="cell-name" title={feature.feature}>{feature.feature}</td>
                <td>{feature.type === "numerical" ? "Numerical" : "Categorical"}</td>
                <td className="num" style={{ color: psiColor(feature.psi, thresholds.psi_warning, thresholds.psi) }}>
                  {fmt(feature.psi, 4)}
                </td>
                <td className="num">{fmtP(feature.p_value)}</td>
                <td className="num">{feature.type === "numerical" ? fmt(feature.reference_mean, 2) : ""}</td>
                <td className="num">{feature.type === "numerical" ? fmt(feature.current_mean, 2) : ""}</td>
                <td className="num">{feature.type === "numerical" ? fmtSigned(feature.mean_shift, 2) : ""}</td>
                <td className="num">{feature.type === "numerical" ? fmtMeanShiftPercent(feature.mean_shift, feature.reference_mean) : ""}</td>
                <td>
                  <span className={`pill ${feature.drifted ? "pill-red" : "pill-green"}`}>
                    <Dot color={feature.drifted ? "#ef4444" : "#22c55e"} />
                    {feature.drifted ? "Drifted" : "Not Drifted"}
                  </span>
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={9} className="empty-cell">No features match the filters</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="note">Mean shift is current minus reference; percentage uses the absolute reference mean. N/A means the reference mean is zero or near zero (less than 1e-9 in magnitude).</p>
    </Card>
  );
}
