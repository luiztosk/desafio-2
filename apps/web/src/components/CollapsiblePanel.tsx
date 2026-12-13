// Collapsible sidebar panel (Plan 58 §D2): heading + toggle owned by
// the wrapper; children stay mounted while collapsed (the body div is
// hidden, never unmounted), so dirty form state survives collapsing.

import { useState } from "react";
import type { ReactNode } from "react";

interface CollapsiblePanelProps {
  panelId: string;
  title: string;
  defaultOpen?: boolean;
  children: ReactNode;
}

export default function CollapsiblePanel({
  panelId,
  title,
  defaultOpen,
  children,
}: CollapsiblePanelProps) {
  const [open, setOpen] = useState(defaultOpen ?? false);

  return (
    <section className="panel" aria-label={title}>
      <h2 className="panel-heading">
        <button
          type="button"
          className="panel-toggle"
          id={`${panelId}-toggle`}
          aria-expanded={open}
          aria-controls={`${panelId}-body`}
          onClick={() => setOpen((prev) => !prev)}
        >
          {title}
          <span className="panel-chevron" aria-hidden="true">
            ⌄
          </span>
        </button>
      </h2>
      <div className="panel-body" id={`${panelId}-body`} hidden={!open}>
        {children}
      </div>
    </section>
  );
}
