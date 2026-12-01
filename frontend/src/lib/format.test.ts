import { fmt, fmtBytes, fmtMeanShiftPercent, fmtP, fmtRelative, fmtSigned, humanize, overallStatusColor, psiColor, signalLabel } from "./format";

describe("format helpers", () => {
  it("formats numbers and missing values", () => {
    expect(fmt(0.123456, 4)).toBe("0.1235");
    expect(fmt(null)).toBe("—");
    expect(fmt(NaN)).toBe("—");
  });

  it("adds an explicit sign for shifts", () => {
    expect(fmtSigned(0.0014)).toBe("+0.0014");
    expect(fmtSigned(-0.1141)).toBe("-0.1141");
    expect(fmtSigned(undefined)).toBe("—");
  });

  it("formats relative mean shifts without dividing by zero or near-zero reference means", () => {
    expect(fmtMeanShiftPercent(10, 40)).toBe("+25.00%");
    expect(fmtMeanShiftPercent(-10, -40)).toBe("-25.00%");
    expect(fmtMeanShiftPercent(1, 0)).toBe("N/A");
    expect(fmtMeanShiftPercent(1, -1e-10)).toBe("N/A");
    expect(fmtMeanShiftPercent(null, 40)).toBe("—");
  });

  it("collapses tiny p-values", () => {
    expect(fmtP(0.00001)).toBe("<0.0001");
    expect(fmtP(0.0421)).toBe("0.0421");
  });

  it("colours PSI by threshold", () => {
    expect(psiColor(0.05, 0.1, 0.2)).toBe("#22c55e");
    expect(psiColor(0.15, 0.1, 0.2)).toBe("#f59e0b");
    expect(psiColor(0.2, 0.1, 0.2)).toBe("#ef4444");
  });

  it("maps statuses to labels and colours, falling back for unknown values", () => {
    expect(signalLabel("critical")).toBe("Critical");
    expect(signalLabel("waiting_for_labels")).toBe("Waiting for labels");
    expect(humanize("rolled_back")).toBe("Rolled back");
    expect(overallStatusColor("Healthy")).toBe("#22c55e");
    expect(overallStatusColor("Something new")).toBe("#64748b");
  });

  it("formats relative times and byte sizes", () => {
    const now = Date.parse("2026-01-01T12:00:00+00:00");
    expect(fmtRelative("2026-01-01T11:59:30+00:00", now)).toBe("30s ago");
    expect(fmtRelative("2026-01-01T10:00:00+00:00", now)).toBe("2 h ago");
    expect(fmtRelative(null, now)).toBe("never");
    expect(fmtBytes(1536)).toBe("1.5 KB");
  });
});
