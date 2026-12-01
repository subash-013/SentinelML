import { useEffect, useState, type ReactNode } from "react";
import { overallStatusColor, signalColor, signalLabel } from "../lib/format";

interface SectionProps {
  id?: string;
  title: string;
  children: ReactNode;
  open?: boolean;
  onToggle?: (open: boolean) => void;
  defaultOpen?: boolean;
}

/** Collapsible dashboard section. Controlled when `open` is given, otherwise self-managed. */
export function Section({ id, title, children, open, onToggle, defaultOpen = true }: SectionProps) {
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const isOpen = open ?? internalOpen;
  const toggle = () => {
    const nextOpen = !isOpen;
    setInternalOpen(nextOpen);
    onToggle?.(nextOpen);
  };
  return (
    <section className="section" id={id}>
      <button className="section-header" onClick={toggle} aria-expanded={isOpen}>
        <span className={`chevron ${isOpen ? "open" : ""}`}>▸</span>
        <h2>{title}</h2>
      </button>
      {isOpen && <div className="section-body">{children}</div>}
    </section>
  );
}

export function Card({ title, children, className = "" }: { title?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={`card ${className}`}>
      {title && <h3 className="card-title">{title}</h3>}
      {children}
    </div>
  );
}

export function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{children}</div>
    </div>
  );
}

export function StatRow({ children }: { children: ReactNode }) {
  return <div className="stat-row">{children}</div>;
}

export function Dot({ color, pulse = false }: { color: string; pulse?: boolean }) {
  return <span className={`dot ${pulse ? "pulse" : ""}`} style={{ background: color, color }} />;
}

/** Signal status (unknown/healthy/warning/critical) as coloured text with a dot. */
export function StatusText({ status, label }: { status: string; label?: string }) {
  const color = signalColor(status);
  return (
    <span className="severity-text" style={{ color }}>
      <Dot color={color} />
      {label ?? signalLabel(status)}
    </span>
  );
}

/** The project's overall status ("Healthy", "Paused", "Setting up", ...) as a pill. */
export function OverallStatusBadge({ status }: { status: string }) {
  const color = overallStatusColor(status);
  return (
    <span className="badge" style={{ color, borderColor: `${color}66`, background: `${color}1a` }} role="status">
      <Dot color={color} pulse={status === "Setting up"} />
      {status}
    </span>
  );
}

export type PillTone = "blue" | "orange" | "green" | "red" | "grey";

export function Pill({ tone, children, title }: { tone: PillTone; children: ReactNode; title?: string }) {
  return (
    <span className={`pill pill-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ErrorNote({ error }: { error: string | null | undefined }) {
  if (!error) return null;
  return (
    <div className="form-error" role="alert">
      {error}
    </div>
  );
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);
  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

/** Clipboard API needs a secure context; plain-HTTP deployments fall back to a hidden textarea. */
async function copyText(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  document.execCommand("copy");
  textarea.remove();
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await copyText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button type="button" className="btn btn-ghost btn-sm" onClick={copy}>
      {copied ? "Copied ✓" : label}
    </button>
  );
}

export function Tabs<T extends string>({ tabs, active, onChange }: { tabs: { key: T; label: string }[]; active: T; onChange: (key: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tab) => (
        <button
          key={tab.key}
          role="tab"
          aria-selected={active === tab.key}
          className={`tab ${active === tab.key ? "active" : ""}`}
          onClick={() => onChange(tab.key)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

/** Compact "key: value" list for arbitrary JSON details. */
export function KeyValues({ values }: { values: Record<string, unknown> }) {
  const entries = Object.entries(values).filter(([, value]) => value !== null && value !== undefined && value !== "");
  if (entries.length === 0) return null;
  return (
    <dl className="kv-inline">
      {entries.map(([key, value]) => (
        <div key={key}>
          <dt>{key.replace(/_/g, " ")}</dt>
          <dd>{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}
