import { useEffect, useRef, useState } from "react";

interface Props {
  options: { value: string; label: string }[];
  selected: string[];
  max: number;
  onChange: (next: string[]) => void;
}

/** Multi-select dropdown with a selection cap. */
export default function MultiSelect({ options, selected, max, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, []);

  const toggle = (value: string) => {
    if (selected.includes(value)) onChange(selected.filter((selectedValue) => selectedValue !== value));
    else if (selected.length < max) onChange([...selected, value]);
  };

  return (
    <div className="multiselect" ref={containerRef}>
      <button
        type="button"
        className="select-btn"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((wasOpen) => !wasOpen)}
      >
        <span className="chips">
          {selected.length === 0 && <span className="placeholder">Select up to {max} features</span>}
          {selected.map((selectedValue) => (
            <span className="chip" key={selectedValue}>
              {selectedValue}
            </span>
          ))}
        </span>
        <span aria-hidden>▾</span>
      </button>
      {open && (
        <ul className="dropdown" role="listbox" aria-multiselectable="true">
          {options.map((option) => {
            const checked = selected.includes(option.value);
            const disabled = !checked && selected.length >= max;
            return (
              <li key={option.value}>
                <label className={disabled ? "disabled" : ""}>
                  <input type="checkbox" checked={checked} disabled={disabled} onChange={() => toggle(option.value)} />
                  {option.label}
                </label>
              </li>
            );
          })}
          <li className="dropdown-hint">
            {selected.length}/{max} selected
          </li>
        </ul>
      )}
    </div>
  );
}
