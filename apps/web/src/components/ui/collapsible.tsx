// Vendored shadcn/ui item: collapsible
// Registry: https://ui.shadcn.com/r/styles/new-york-v4/collapsible.json
// Source: hand-vendored from registry JSON 2026-12-14 (shadcn CLI 4.24.1
// is the pinned devDependency; interactive CLI init was not run — see
// Plan 72 P0+P1 outcome). registryDependencies: none (field absent in
// registry JSON); registry dependencies: radix-ui.
// Adaptations: none (no cn import upstream; file contains no literals
// beyond utility-free Radix composition). No logic changes.

"use client"

import { Collapsible as CollapsiblePrimitive } from "radix-ui"

function Collapsible({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.Root>) {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...props} />
}

function CollapsibleTrigger({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleTrigger>) {
  return (
    <CollapsiblePrimitive.CollapsibleTrigger
      data-slot="collapsible-trigger"
      {...props}
    />
  )
}

function CollapsibleContent({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleContent>) {
  return (
    <CollapsiblePrimitive.CollapsibleContent
      data-slot="collapsible-content"
      {...props}
    />
  )
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent }
