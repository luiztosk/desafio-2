// Collapsible sidebar panel (Plan 58 §D2, Plan 72 P1): Radix
// Collapsible primitives (ui/collapsible) behind this wrapper. The
// wrapper keeps the exact DOM/aria contract the frozen tests pin:
// section.panel[aria-label=title], toggle button with
// aria-expanded/aria-controls, and a body div that stays mounted
// (hidden, never unmounted) while collapsed so dirty form state
// survives collapsing. forceMount keeps Radix content present; the
// wrapper-owned `hidden` prop (spread after Radix's own) mirrors the
// authored hidden-attribute law.

import { useState } from "react";
import type { ReactNode } from "react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "./ui/collapsible";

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
    <Collapsible open={open} onOpenChange={setOpen} asChild>
      <section className="panel" aria-label={title}>
        <h2 className="panel-heading">
          <CollapsibleTrigger asChild aria-controls={`${panelId}-body`}>
            <button
              type="button"
              className="panel-toggle"
              id={`${panelId}-toggle`}
            >
              {title}
              <span className="panel-chevron" aria-hidden="true">
                ⌄
              </span>
            </button>
          </CollapsibleTrigger>
        </h2>
        <CollapsibleContent
          forceMount
          id={`${panelId}-body`}
          className="panel-body"
          hidden={!open}
        >
          {children}
        </CollapsibleContent>
      </section>
    </Collapsible>
  );
}
