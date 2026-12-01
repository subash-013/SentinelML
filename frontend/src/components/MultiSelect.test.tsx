import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import MultiSelect from "./MultiSelect";

const options = ["age", "education", "sex", "income"].map((featureName) => ({ value: featureName, label: featureName }));

function Harness() {
  const [selectedValues, setSelectedValues] = useState<string[]>([]);
  return <MultiSelect options={options} selected={selectedValues} max={3} onChange={setSelectedValues} />;
}

describe("MultiSelect", () => {
  it("allows at most three selections", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button"));
    for (const name of ["age", "education", "sex"]) fireEvent.click(screen.getByLabelText(name));
    expect(screen.getByLabelText("income")).toBeDisabled();
    expect(screen.getByText("3/3 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("age"));
    expect(screen.getByLabelText("income")).toBeEnabled();
  });
});
