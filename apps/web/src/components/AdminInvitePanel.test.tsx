// @vitest-environment jsdom
// AdminInvitePanel lifted-state contract (Plan 78 P2-3): the draft
// state lives in useInviteState (owned above the Sheet by
// AccountSheet) and the presentational panel wires it through:
// email/admin edits, submit-button enablement (non-blank email),
// in-flight disabling, trimmed submit payload, and outcome copy.

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AdminInvitePanel, { useInviteState } from "./AdminInvitePanel";

vi.mock("../apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../apiClient")>();
  return { ...actual, createInvite: vi.fn() };
});

import { ApiError, createInvite } from "../apiClient";
import type { InviteResponse } from "../types";

const createInviteMock = vi.mocked(createInvite);

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  createInviteMock.mockResolvedValue({
    status: "invited",
    email: "convidado@example.com",
    admin: false,
  });
});

// Plan 78 P2-3: compose hook + presentational panel exactly as
// AccountSheet does.
function InviteHarness(props: {
  token: string;
  onError: (error: ApiError) => void;
}) {
  const state = useInviteState({ token: props.token, onError: props.onError });
  return <AdminInvitePanel state={state} />;
}

function renderInvite() {
  const onError = vi.fn();
  const utils = render(
    <InviteHarness token="invite-token" onError={onError} />,
  );
  return { ...utils, onError };
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: "Enviar convite",
  }) as HTMLButtonElement;
}

describe("AdminInvitePanel lifted state (Plan 78 P2-3)", () => {
  it("submits the trimmed email with the admin flag and shows the invited copy", async () => {
    renderInvite();

    // Blank email: submit stays disabled.
    expect(submitButton().disabled).toBe(true);

    fireEvent.change(screen.getByLabelText("E-mail"), {
      target: { value: "  convidado@example.com  " },
    });
    expect(submitButton().disabled).toBe(false);
    fireEvent.click(screen.getByLabelText("Tornar administrador"));

    fireEvent.click(submitButton());
    expect(await screen.findByText("Convite enviado.")).toBeTruthy();
    expect(createInviteMock).toHaveBeenCalledTimes(1);
    expect(createInviteMock).toHaveBeenCalledWith("invite-token", {
      email: "convidado@example.com",
      admin: true,
    });
  });

  it("disables every control while the invite submit is in flight", async () => {
    renderInvite();
    let resolveInvite: (value: InviteResponse) => void = () => {};
    createInviteMock.mockReturnValue(
      new Promise<InviteResponse>((resolve) => {
        resolveInvite = resolve;
      }),
    );

    fireEvent.change(screen.getByLabelText("E-mail"), {
      target: { value: "convidado@example.com" },
    });
    fireEvent.click(submitButton());

    await waitFor(() => {
      expect(submitButton().disabled).toBe(true);
    });
    expect(
      screen.getByLabelText("E-mail"),
    ).toHaveProperty("disabled", true);
    expect(
      screen.getByLabelText("Tornar administrador"),
    ).toHaveProperty("disabled", true);

    await act(async () => {
      resolveInvite({
        status: "invited",
        email: "convidado@example.com",
        admin: false,
      });
    });
    expect(await screen.findByText("Convite enviado.")).toBeTruthy();
    expect(submitButton().disabled).toBe(false);
  });
});
