// @vitest-environment jsdom
// Vendored shadcn/ui mount probes (Plan 72 P1): sheet and
// dropdown-menu are vendored but NOT wired into App surfaces — Sheet
// (Radix Dialog) unmounts/portal-overlays its content, which would
// break the side panel's mounted-while-hidden dirty-state law and
// desktop inline layout; DropdownMenu menu semantics conflict with
// UserWidget's pinned aria-controls="side-panel" contract. These
// tests prove the vendored primitives compile and mount (open /
// Escape-close / item render) in jsdom so the deferral is evidence,
// not dead code. See Plan 72 P0+P1 outcome.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "./ui/sheet";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

afterEach(() => {
  cleanup();
});

function SheetProbe({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        onOpenChange(next);
      }}
    >
      <SheetTrigger>Open sheet probe</SheetTrigger>
      <SheetContent>
        <SheetTitle>Sheet probe title</SheetTitle>
        <p>Sheet probe body</p>
      </SheetContent>
    </Sheet>
  );
}

describe("vendored Sheet (ui/sheet)", () => {
  it("mounts content on trigger click and closes on Escape", () => {
    const onOpenChange = vi.fn<(open: boolean) => void>();
    render(<SheetProbe onOpenChange={onOpenChange} />);

    fireEvent.click(screen.getByRole("button", { name: "Open sheet probe" }));
    expect(onOpenChange).toHaveBeenCalledWith(true);
    const dialog = screen.getByRole("dialog");
    expect(dialog.textContent).toContain("Sheet probe body");

    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });
});

describe("vendored DropdownMenu (ui/dropdown-menu)", () => {
  it("opens on trigger interaction and renders its item", () => {
    render(
      <DropdownMenu>
        <DropdownMenuTrigger>Open menu probe</DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem>Menu item probe</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>,
    );

    const trigger = screen.getByRole("button", { name: "Open menu probe" });
    // Radix MenuTrigger opens on pointerdown (button 0, which jsdom
    // PointerEvent does not carry reliably) or on ArrowDown — the
    // keyboard path is the deterministic jsdom equivalent.
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menuitem", { name: "Menu item probe" })).toBeTruthy();
  });
});
