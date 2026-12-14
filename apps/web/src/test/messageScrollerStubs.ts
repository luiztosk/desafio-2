// @shadcn/react MessageScroller needs observers jsdom lacks; no-op
// stubs keep scroll geometry out of jsdom (browser probe is truth).
// Shared by App.test.tsx and ChatPanel.test.tsx: one copy only (the
// verbatim duplicate in both files was a 150-token jscpd clone).

import { vi } from "vitest";

class NoopResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

class NoopIntersectionObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
  takeRecords(): [] {
    return [];
  }
}

export function installMessageScrollerTestStubs(): void {
  vi.stubGlobal("ResizeObserver", NoopResizeObserver);
  vi.stubGlobal("IntersectionObserver", NoopIntersectionObserver);
  Element.prototype.scrollIntoView = () => undefined;
}
