// Authenticated-shell owner (Plan 78 P2-3, Plan 80 FE-1 ACC-115):
// the header widget is the Sheet trigger (no menu in between), and
// the opened Sheet is headed by the static widget identity row with
// the sole Sair directly under it. Settings and invite state stay
// lifted above the Sheet, called unconditionally on every render, so
// closing the Sheet (which unmounts only presentational DOM) never
// resets drafts and reopening never refetches (§7.1
// state-persistence law). App renders this only in its authenticated
// branch, so mount-on-login / unmount-on-sign-out lifecycle is
// unchanged: no draft or fetched data can leak across accounts.
// Sign-out stays App-owned; this panel's Sair button is the sole
// sign-out control in the app. Traces left the Sheet in FE-1 (D2);
// FE-2 remounts its owner in the split view.

import { useState } from "react";
import type { ApiError } from "../apiClient";
import AdminInvitePanel, { useInviteState } from "./AdminInvitePanel";
import CollapsiblePanel from "./CollapsiblePanel";
import SettingsPanel, { useSettingsState } from "./SettingsPanel";
import UserWidget from "./UserWidget";
import { Button } from "./ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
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

  const [sheetOpen, setSheetOpen] = useState(false);

  return (
    <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
      <SheetTrigger asChild>
        <UserWidget email={email} isAdmin={isAdmin} />
      </SheetTrigger>
      <SheetContent side="right" className="account-sheet-content">
        {/* First visible element: the static widget identity header.
            The Radix a11y pair stays screen-reader only (no visible
            SheetHeader) so the dialog keeps a valid title and
            aria-describedby with no new visible copy. */}
        <UserWidget email={email} isAdmin={isAdmin} interactive={false} />
        <SheetTitle className="sr-only">Painel</SheetTitle>
        <SheetDescription className="sr-only">
          Painel do usuário
        </SheetDescription>
        <div className="sign-out-row">
          <Button type="button" onClick={onSignOut}>
            Sair
          </Button>
        </div>
        <CollapsiblePanel panelId="panel-settings" title="Configurações">
          <SettingsPanel state={settings} />
        </CollapsiblePanel>
        {isAdmin ? (
          <CollapsiblePanel panelId="panel-invites" title="Convidar usuário">
            <AdminInvitePanel state={invites} />
          </CollapsiblePanel>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
