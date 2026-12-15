// Authenticated-shell owner (Plan 78 P2-3, ACC-115): owns the avatar
// DropdownMenu and the side Sheet, and — above both — every piece of
// panel state (settings, invites, traces hooks). App renders this only
// in its authenticated branch, so the mount-on-login /
// unmount-on-sign-out lifecycle is exactly the old inline panel's: no
// draft or fetched data can leak across accounts, and closing the
// Sheet (which unmounts only presentational DOM) never resets state
// (§7.1 state-persistence law). Sign-out stays App-owned; the menu's
// Sair item is the sole sign-out control in the app.

import { useEffect, useRef, useState } from "react";
import type { ApiError } from "../apiClient";
import AdminInvitePanel, { useInviteState } from "./AdminInvitePanel";
import CollapsiblePanel from "./CollapsiblePanel";
import SettingsPanel, { useSettingsState } from "./SettingsPanel";
import TracePanel, { useTracesState } from "./TracePanel";
import UserWidget from "./UserWidget";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "./ui/sheet";

interface AccountSheetProps {
  token: string;
  resolveToken: () => Promise<string>;
  resetEpoch: number;
  onError: (error: ApiError) => void;
  onSignOut: () => void;
  email: string | null;
  isAdmin: boolean;
}

type SectionToggleId =
  | "panel-settings-toggle"
  | "panel-invites-toggle"
  | "panel-traces-toggle";

export default function AccountSheet({
  token,
  resolveToken,
  resetEpoch,
  onError,
  onSignOut,
  email,
  isAdmin,
}: AccountSheetProps) {
  // Lifted panel state: hooks run unconditionally on every render, above
  // the Sheet/Dialog boundary, so open/close never resets them. The
  // invite hook is called for non-admins too (no effects, no fetches);
  // its panel renders only for admins, exactly as before.
  const settings = useSettingsState({ token, resolveToken, resetEpoch, onError });
  const invites = useInviteState({ token, onError });
  const traces = useTracesState({ token, resolveToken, onError });

  const [menuOpen, setMenuOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const pendingFocusIdRef = useRef<SectionToggleId | null>(null);

  const focusPendingToggle = () => {
    const toggleId = pendingFocusIdRef.current;
    pendingFocusIdRef.current = null;
    if (toggleId !== null) {
      document.getElementById(toggleId)?.focus();
    }
  };

  // Menu item -> open the Sheet, then land focus on that section's
  // toggle. The requestAnimationFrame runs after the Dialog mounts, so
  // Radix's own open autofocus (close button) cannot steal it back.
  const openSection = (toggleId: SectionToggleId) => {
    pendingFocusIdRef.current = toggleId;
    if (sheetOpen) {
      requestAnimationFrame(focusPendingToggle);
    } else {
      setSheetOpen(true);
    }
  };

  useEffect(() => {
    if (!sheetOpen || pendingFocusIdRef.current === null) {
      return;
    }
    const frame = requestAnimationFrame(focusPendingToggle);
    return () => cancelAnimationFrame(frame);
    // sheetOpen is the only intended trigger; the pending id rides a ref.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sheetOpen]);

  return (
    <>
      <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
        <DropdownMenuTrigger asChild>
          <UserWidget email={email} isAdmin={isAdmin} />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuLabel>
            {email ?? "Sessão ativa"}
            {isAdmin ? (
              <>
                {" "}
                <span className="status-badge">Administrador</span>
              </>
            ) : null}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={() => openSection("panel-settings-toggle")}
          >
            Configurações
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => openSection("panel-traces-toggle")}>
            Traces
          </DropdownMenuItem>
          {isAdmin ? (
            <DropdownMenuItem
              onSelect={() => openSection("panel-invites-toggle")}
            >
              Convidar usuário
            </DropdownMenuItem>
          ) : null}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={onSignOut}>Sair</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent side="right" className="account-sheet-content">
          <SheetHeader>
            <SheetTitle>Painel</SheetTitle>
            {/* Radix Dialog a11y: description reuses the aside's former
                aria-label copy, screen-reader only — no new visible
                copy, and the dialog keeps a valid aria-describedby. */}
            <SheetDescription className="sr-only">
              Painel do usuário
            </SheetDescription>
          </SheetHeader>
          <CollapsiblePanel panelId="panel-settings" title="Configurações">
            <SettingsPanel state={settings} />
          </CollapsiblePanel>
          {isAdmin ? (
            <CollapsiblePanel panelId="panel-invites" title="Convidar usuário">
              <AdminInvitePanel state={invites} />
            </CollapsiblePanel>
          ) : null}
          <CollapsiblePanel panelId="panel-traces" title="Traces">
            <TracePanel state={traces} />
          </CollapsiblePanel>
        </SheetContent>
      </Sheet>
    </>
  );
}
