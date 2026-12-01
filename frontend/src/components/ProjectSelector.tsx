import { useEffect, useRef, useState } from "react";
import { overallStatusColor } from "../lib/format";
import type { ProjectSummary } from "../lib/types";
import { Dot } from "./ui";

interface Props {
  projects: ProjectSummary[];
  selectedProjectId: number | null;
  onSelect: (projectId: number) => void;
}

export default function ProjectSelector({ projects, selectedProjectId, onSelect }: Props) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const selected = projects.find((entry) => entry.project.id === selectedProjectId);

  useEffect(() => {
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, []);

  if (projects.length === 0) return null;
  return (
    <div className="project-selector" ref={containerRef}>
      <button
        type="button"
        className="select-btn"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Select project"
        onClick={() => setOpen((wasOpen) => !wasOpen)}
      >
        {selected && <Dot color={overallStatusColor(selected.overall_status)} />}
        <span className="project-selector-name">{selected?.project.name ?? "Select a project"}</span>
        <span aria-hidden>▾</span>
      </button>
      {open && (
        <ul className="dropdown" role="listbox" aria-label="Projects">
          {projects.map((entry) => (
            <li key={entry.project.id} role="option" aria-selected={entry.project.id === selectedProjectId}>
              <button
                type="button"
                className={`project-option ${entry.project.id === selectedProjectId ? "selected" : ""}`}
                onClick={() => {
                  onSelect(entry.project.id);
                  setOpen(false);
                }}
              >
                <Dot color={overallStatusColor(entry.overall_status)} />
                <span className="project-option-name">{entry.project.name}</span>
                <span className="project-option-status" style={{ color: overallStatusColor(entry.overall_status) }}>
                  {entry.overall_status}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
