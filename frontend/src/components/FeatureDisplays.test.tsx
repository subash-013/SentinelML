import { render, screen, within } from "@testing-library/react";
import FeatureImportance from "./FeatureImportance";
import FeatureTable from "./FeatureTable";
import type { FeatureDrift, FeatureImportance as Importance } from "../lib/types";

describe("feature displays", () => {
  it("labels low-importance features without implying they were removed", () => {
    const importance: Importance = {
      model_version: 1,
      available_versions: [1],
      total_features: 1,
      important_features: 0,
      dropped_features: 1,
      features: [{ feature: "age", type: "numerical", importance_mean: 0.0002, importance_std: 0.0001, dropped: true }],
    };
    render(<FeatureImportance importance={importance} hasModel onVersionChange={() => {}} />);
    expect(screen.getByText("Low Importance Features")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Low Importance" })).toBeInTheDocument();
    expect(screen.getByText(/they are not removed from the model/)).toBeInTheDocument();
    expect(screen.queryByText("Dropped Features")).not.toBeInTheDocument();
  });

  it("shows absolute and percentage shifts for numerical features only", () => {
    const base: FeatureDrift = {
      feature: "age", type: "numerical", psi: 0.1, p_value: 0.5, js_divergence: 0.01,
      reference_mean: 40, current_mean: 50, mean_shift: 10, drifted: false, level: "stable",
    };
    const features: FeatureDrift[] = [
      base,
      { ...base, feature: "zero", reference_mean: 0, current_mean: 10 },
      { ...base, feature: "category", type: "categorical", reference_mean: null, current_mean: null, mean_shift: null },
    ];
    render(<FeatureTable features={features} thresholds={{ psi: 0.2, psi_warning: 0.1 }} />);
    const age = screen.getByText("age").closest("tr")!;
    expect(within(age).getByText("+10.00")).toBeInTheDocument();
    expect(within(age).getByText("+25.00%")).toBeInTheDocument();
    expect(within(screen.getByText("zero").closest("tr")!).getByText("N/A")).toBeInTheDocument();
    const cells = within(screen.getByText("category").closest("tr")!).getAllByRole("cell");
    expect(cells[6]).toBeEmptyDOMElement();
    expect(cells[7]).toBeEmptyDOMElement();
  });
});
