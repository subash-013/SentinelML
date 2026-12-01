import type { NumericSettingKey } from "./types";

export interface SettingField {
  key: NumericSettingKey;
  label: string;
  hint: string;
}

export const SETTING_GROUPS: { title: string; fields: SettingField[] }[] = [
  {
    title: "Batching",
    fields: [
      { key: "batch_size", label: "Batch size (events)", hint: "Events analysed together in one drift check" },
      { key: "max_batch_wait_minutes", label: "Max batch wait (min)", hint: "A smaller, partial batch is analysed after this wait" },
    ],
  },
  {
    title: "Drift thresholds",
    fields: [
      { key: "psi_threshold", label: "PSI threshold", hint: "PSI at or above this marks a feature as drifted" },
      { key: "psi_warning_threshold", label: "PSI warning", hint: "PSI at or above this is shown as a warning" },
      { key: "ks_threshold", label: "KS p-value", hint: "Numerical features also need a KS p-value below this" },
      { key: "chi_threshold", label: "Chi-square p-value", hint: "Categorical features also need a chi-square p-value below this" },
      { key: "severe_feature_ratio", label: "Critical feature share", hint: "Share of drifted features that makes data drift critical" },
    ],
  },
  {
    title: "Performance",
    fields: [
      { key: "min_labels_for_performance", label: "Min labels", hint: "Labelled events needed before performance is judged" },
      { key: "performance_warning_drop", label: "Warning drop", hint: "Metric drop below the baseline that raises a warning" },
      { key: "performance_critical_drop", label: "Critical drop", hint: "Metric drop below the baseline that is critical" },
    ],
  },
  {
    title: "Retraining",
    fields: [
      { key: "cooldown_batches", label: "Cooldown (batches)", hint: "Batches to wait after each retraining attempt" },
      { key: "min_improvement", label: "Min improvement", hint: "How much a candidate must beat the current model on the holdout" },
    ],
  },
];

/** Number of decimals implied by a limit step, so 0.005 displays as 0.005 and 50 as 50. */
export function stepDecimals(step: number): number {
  const text = String(step);
  return text.includes(".") ? text.length - text.indexOf(".") - 1 : 0;
}
