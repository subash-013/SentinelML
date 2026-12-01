import type { CSSProperties } from "react";
import createPlotlyComponent from "react-plotly.js/factory";
import Plotly from "plotly.js-basic-dist-min";

const Plot = createPlotlyComponent(Plotly);

export const PALETTE = {
  text: "#cbd5e1",
  muted: "#64748b",
  grid: "#1e293b",
  blue: "#38bdf8",
  orange: "#fb923c",
  green: "#34d399",
  red: "#ef4444",
  amber: "#f59e0b",
  multi: ["#38bdf8", "#c084fc", "#facc15", "#34d399", "#fb7185"],
};

type Layout = Record<string, unknown>;

export function baseLayout(overrides: Layout = {}): Layout {
  const { xaxis, yaxis, legend, margin, ...rest } = overrides as Record<string, Layout | undefined>;
  return {
    autosize: true,
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { color: PALETTE.text, family: "Inter, system-ui, sans-serif", size: 12 },
    margin: { l: 56, r: 16, t: 12, b: 44, ...(margin ?? {}) },
    hovermode: "x unified",
    hoverlabel: { bgcolor: "#0f172a", bordercolor: "#334155", font: { color: "#e2e8f0" } },
    legend: { orientation: "h", y: -0.22, font: { size: 11 }, ...(legend ?? {}) },
    xaxis: { gridcolor: PALETTE.grid, zerolinecolor: PALETTE.grid, linecolor: PALETTE.grid, ...(xaxis ?? {}) },
    yaxis: { gridcolor: PALETTE.grid, zerolinecolor: PALETTE.grid, linecolor: PALETTE.grid, ...(yaxis ?? {}) },
    ...rest,
  };
}

/** Horizontal dashed threshold line spanning the plot width (paper x-coordinates). */
export function hLine(y: number, color: string, name: string): Layout {
  return {
    type: "line",
    xref: "paper",
    x0: 0,
    x1: 1,
    yref: "y",
    y0: y,
    y1: y,
    line: { color, width: 1.5, dash: "dash" },
    name,
  };
}

export function hLineLabel(y: number, color: string, text: string): Layout {
  return {
    xref: "paper",
    x: 1,
    xanchor: "right",
    yref: "y",
    y,
    yanchor: "bottom",
    text,
    showarrow: false,
    font: { color, size: 10 },
  };
}

interface Props {
  data: unknown[];
  layout?: Layout;
  height?: number;
  style?: CSSProperties;
}

export default function Chart({ data, layout, height = 300, style }: Props) {
  return (
    <Plot
      data={data}
      layout={baseLayout(layout)}
      config={{ displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d", "toImage"] }}
      useResizeHandler
      style={{ width: "100%", height, ...style }}
    />
  );
}
