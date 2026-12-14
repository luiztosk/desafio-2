// Class-name merger for vendored shadcn/ui primitives: clsx for
// conditional composition, tailwind-merge for conflict resolution.
// Authored here (Plan 72 §5.2) instead of the upstream `cn` package so
// vendored files keep one local util behind the `@/lib/utils` alias.

import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
