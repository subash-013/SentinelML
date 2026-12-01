import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import DistributionPanel, { dropEmptyCategories } from "./DistributionPanel";
import type { CategoricalDistribution, NumericalDistribution } from "../lib/types";

vi.mock("./Chart", () => ({
  default: ({ data }: { data: unknown[] }) => <div data-testid="chart">{data.length} traces</div>,
  PALETTE: { blue: "", orange: "" },
}));
vi.mock("./ui", async (importOriginal) => ({ ...(await importOriginal<object>()), Card: ({ title, children }: { title?: string; children: ReactNode }) => <div><h3>{title}</h3>{children}</div> }));

const stats = { psi: 0.3, pValue: 0.001, drifted: true, distributionShift: 0.05, meanShift: 1 };

const categorical: CategoricalDistribution = {
  type: "categorical",
  categories: ["A", "B", "Other"],
  reference_pct: [60, 40, 0],
  current_pct: [30, 70, 0],
  change_pct: [-30, 30, 0],
};
const numerical: NumericalDistribution = {
  type: "numerical",
  grid: [0, 1],
  reference: [0.1, 0.2],
  current: [0.2, 0.1],
  summary: {
    reference: { mean: 1, median: 1, std: 1, min: 0, max: 2 },
    current: { mean: 2, median: 2, std: 1, min: 0, max: 4 },
  },
};

describe("DistributionPanel", () => {
  it("numerical features show summary and drift cards (two side cards)", () => {
    render(<DistributionPanel distribution={numerical} stats={stats} />);
    expect(screen.getByText("Summary Statistics")).toBeInTheDocument();
    expect(screen.getByText("Drift Statistics")).toBeInTheDocument();
    expect(screen.getByText("KS p-value")).toBeInTheDocument();
    expect(screen.getByText("Mean Shift (absolute)")).toBeInTheDocument();
    expect(screen.getByText("+1.000")).toBeInTheDocument();
    expect(screen.getByText("Mean Shift (%)")).toBeInTheDocument();
    expect(screen.getByText("+100.00%")).toBeInTheDocument();
  });

  it("categorical features show one drift card, chi-square p-value and the category table", () => {
    render(<DistributionPanel distribution={categorical} stats={stats} />);
    expect(screen.queryByText("Summary Statistics")).not.toBeInTheDocument();
    expect(screen.getByText("Chi-Square p-value")).toBeInTheDocument();
    expect(screen.queryByText("Mean Shift (%)")).not.toBeInTheDocument();
    expect(screen.getByText("Category Drift Summary")).toBeInTheDocument();
    expect(screen.getByText("-30.0")).toBeInTheDocument();
    expect(screen.getByText("+30.0")).toBeInTheDocument();
  });

  it("drops categories that are empty in both distributions", () => {
    expect(dropEmptyCategories(categorical).categories).toEqual(["A", "B"]);
  });
});
