import type { CategoricalDistribution, NumericalDistribution, Distribution, SummaryStats } from "../lib/types";
import { fmt, fmtMeanShiftPercent, fmtP, fmtSigned, SIGNAL_COLOR } from "../lib/format";
import Chart, { PALETTE } from "./Chart";
import { Card, Dot } from "./ui";

const CATEGORY_COLORS = ["#38bdf8", "#818cf8", "#c084fc", "#f472b6", "#fb923c", "#facc15", "#34d399", "#2dd4bf", "#60a5fa", "#a3e635"];

export interface DriftStats {
  psi: number;
  pValue: number;
  drifted: boolean;
  distributionShift: number;
  meanShift?: number | null;
}

function SummaryCard({ summary }: { summary: { reference: SummaryStats; current: SummaryStats } }) {
  const rows: [string, keyof SummaryStats][] = [
    ["Mean", "mean"],
    ["Median", "median"],
    ["Standard Deviation", "std"],
    ["Minimum", "min"],
    ["Maximum", "max"],
  ];
  return (
    <Card title="Summary Statistics">
      <table className="kv-table">
        <thead>
          <tr>
            <th />
            <th className="num">Reference</th>
            <th className="num">Current</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, key]) => (
            <tr key={key}>
              <td>{label}</td>
              <td className="num">{fmt(summary.reference[key], 2)}</td>
              <td className="num">{fmt(summary.current[key], 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function DriftStatsCard({ stats, pLabel, numerical, referenceMean }: { stats: DriftStats; pLabel: string; numerical: boolean; referenceMean?: number | null }) {
  const color = stats.drifted ? SIGNAL_COLOR.critical : SIGNAL_COLOR.healthy;
  return (
    <Card title="Drift Statistics">
      <table className="kv-table">
        <tbody>
          <tr>
            <td>PSI</td>
            <td className="num">{fmt(stats.psi, 4)}</td>
          </tr>
          <tr>
            <td>{pLabel}</td>
            <td className="num">{fmtP(stats.pValue)}</td>
          </tr>
          <tr>
            <td>Drift Status</td>
            <td className="num" style={{ color }}>
              <Dot color={color} /> {stats.drifted ? "Drifted" : "Not Drifted"}
            </td>
          </tr>
          {numerical && (
            <>
              <tr>
                <td>Mean Shift (absolute)</td>
                <td className="num">{fmtSigned(stats.meanShift ?? null, 3)}</td>
              </tr>
              <tr>
                <td>Mean Shift (%)</td>
                <td className="num" title="Change divided by the absolute reference mean; N/A when the mean is near zero.">
                  {fmtMeanShiftPercent(stats.meanShift, referenceMean)}
                </td>
              </tr>
            </>
          )}
          <tr>
            <td>Distribution Shift (JS)</td>
            <td className="num">{fmt(stats.distributionShift, 4)}</td>
          </tr>
        </tbody>
      </table>
    </Card>
  );
}

function KdeChart({ distribution }: { distribution: NumericalDistribution }) {
  return (
    <Card title="Reference vs Current Distribution (KDE)">
      <Chart
        height={340}
        data={[
          { x: distribution.grid, y: distribution.reference, type: "scatter", mode: "lines", name: "Reference", line: { color: PALETTE.blue, width: 2.5, shape: "spline" }, fill: "tozeroy", fillcolor: "rgba(56,189,248,0.18)" },
          { x: distribution.grid, y: distribution.current, type: "scatter", mode: "lines", name: "Current batch", line: { color: PALETTE.orange, width: 2.5, shape: "spline" }, fill: "tozeroy", fillcolor: "rgba(251,146,60,0.18)" },
        ]}
        layout={{ xaxis: { title: { text: "Value" } }, yaxis: { title: { text: "Density" }, rangemode: "tozero" } }}
      />
    </Card>
  );
}

function StackedBars({ distribution }: { distribution: CategoricalDistribution }) {
  return (
    <Card title="Category Distribution (% of rows)">
      <Chart
        height={250}
        data={distribution.categories.map((category, categoryIndex) => ({
          type: "bar",
          orientation: "h",
          name: category,
          y: ["Reference", "Current"],
          x: [distribution.reference_pct[categoryIndex], distribution.current_pct[categoryIndex]],
          text: [distribution.reference_pct[categoryIndex], distribution.current_pct[categoryIndex]].map((percent) => (percent >= 5 ? `${percent.toFixed(0)}%` : "")),
          textposition: "inside",
          insidetextanchor: "middle",
          marker: { color: category === "Other" ? "#64748b" : CATEGORY_COLORS[categoryIndex % CATEGORY_COLORS.length] },
          hovertemplate: `${category}: %{x:.1f}%<extra>%{y}</extra>`,
        }))}
        layout={{
          barmode: "stack",
          hovermode: "closest",
          xaxis: { range: [0, 100], title: { text: "Share of rows (%)" } },
          yaxis: { autorange: "reversed" },
          legend: { y: -0.7 },
          margin: { l: 80, b: 60 },
        }}
      />
    </Card>
  );
}

function CategoryTable({ distribution }: { distribution: CategoricalDistribution }) {
  return (
    <Card title="Category Drift Summary">
      <div className="table-scroll" style={{ maxHeight: 300 }}>
        <table className="table">
          <thead>
            <tr>
              <th>Category</th>
              <th className="num">Reference %</th>
              <th className="num">Current %</th>
              <th className="num">Change %</th>
            </tr>
          </thead>
          <tbody>
            {distribution.categories.map((category, categoryIndex) => (
              <tr key={category}>
                <td>{category}</td>
                <td className="num">{distribution.reference_pct[categoryIndex].toFixed(1)}</td>
                <td className="num">{distribution.current_pct[categoryIndex].toFixed(1)}</td>
                <td className="num" style={{ color: distribution.change_pct[categoryIndex] >= 0 ? "#22c55e" : "#ef4444" }}>
                  {fmtSigned(distribution.change_pct[categoryIndex], 1)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** Remove categories absent from both reference and current data (e.g. an unused "Other" bucket). */
export function dropEmptyCategories(distribution: CategoricalDistribution): CategoricalDistribution {
  const isCategoryKept = distribution.categories.map((_, categoryIndex) => distribution.reference_pct[categoryIndex] > 0 || distribution.current_pct[categoryIndex] > 0);
  const keepNonEmpty = <T,>(values: T[]) => values.filter((_, categoryIndex) => isCategoryKept[categoryIndex]);
  return {
    type: "categorical",
    categories: keepNonEmpty(distribution.categories),
    reference_pct: keepNonEmpty(distribution.reference_pct),
    current_pct: keepNonEmpty(distribution.current_pct),
    change_pct: keepNonEmpty(distribution.change_pct),
  };
}

/** Numerical -> KDE + two cards; categorical -> stacked bars + one card + category table. */
export default function DistributionPanel({ distribution, stats }: { distribution?: Distribution; stats: DriftStats }) {
  if (!distribution) return null;
  if (distribution.type === "categorical") distribution = dropEmptyCategories(distribution);
  if (distribution.type === "numerical") {
    return (
      <div className="dist-layout">
        <KdeChart distribution={distribution} />
        <div className="dist-side">
          <SummaryCard summary={distribution.summary} />
          <DriftStatsCard stats={stats} pLabel="KS p-value" numerical referenceMean={distribution.summary.reference.mean} />
        </div>
      </div>
    );
  }
  return (
    <>
      <div className="dist-layout">
        <StackedBars distribution={distribution} />
        <div className="dist-side">
          <DriftStatsCard stats={stats} pLabel="Chi-Square p-value" numerical={false} />
        </div>
      </div>
      <CategoryTable distribution={distribution} />
    </>
  );
}
