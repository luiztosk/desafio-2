// @vitest-environment jsdom
// Own-traces panel contract (Plan 69 §D-F): auto-load on mount via
// loadOwnTraces (no user/limit inputs), "Atualizar" refresh with an
// in-flight guard keeping stale rows, fresh-token resolution with
// held-token fallback, verbatim row rendering, empty copy, and the
// 401/403/422/generic error taxonomy.

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TracePanel, { useTracesState } from "./TracePanel";
import type { AdminTracesResponse, TraceRecordView } from "../types";

vi.mock("../apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../apiClient")>();
  return { ...actual, loadOwnTraces: vi.fn(), loadAdminTraces: vi.fn() };
});

import { ApiError, loadOwnTraces } from "../apiClient";

const loadOwnTracesMock = vi.mocked(loadOwnTraces);

const SAMPLE_TRACE: TraceRecordView = {
  task_id: "task-1",
  user_id: "row-sub-must-not-render",
  created_at: "2026-12-13T10:00:00+00:00",
  status: "completed",
  cap_usdc: 0.05,
  spend_total_usdc: 0.01,
  commits: [
    { store: "ChinaStore", product_id: "p1", coupon_code: "PRIMEIRA30" },
    { store: "LojasMara", product_id: "p2", coupon_code: null },
  ],
  blocked: [
    {
      blocked: "spending_cap",
      tool: "checkout",
      required: 0.1,
      remaining: 0.02,
    },
    { reason: "cap", detail: "extra-info" },
  ],
};

const SAMPLE_RESPONSE: AdminTracesResponse = {
  traces: [SAMPLE_TRACE],
  count: 1,
  limit: 20,
  user_id: "user-123",
};

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  loadOwnTracesMock.mockResolvedValue(SAMPLE_RESPONSE);
});

// Plan 78 P2-3: the hook owns fetched traces above the Sheet; this
// harness composes hook + presentational panel exactly as
// AccountSheet does. All assertions below are unchanged.
function TraceHarness(props: {
  token: string;
  resolveToken?: () => Promise<string>;
  onError: (error: ApiError) => void;
}) {
  const state = useTracesState({
    token: props.token,
    resolveToken: props.resolveToken,
    onError: props.onError,
  });
  return <TracePanel state={state} />;
}

function renderPanel(
  overrides: Partial<{
    token: string;
    resolveToken: () => Promise<string>;
  }> = {},
) {
  const onError = vi.fn();
  const utils = render(
    <TraceHarness token="held-token" onError={onError} {...overrides} />,
  );
  return { ...utils, onError };
}

function refreshButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Atualizar" }) as HTMLButtonElement;
}

describe("TracePanel mount auto-load (Plan 69 §D-F)", () => {
  it("auto-loads own traces once on mount with the held token", async () => {
    renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token");
  });

  it("renders no user_id or limit inputs", async () => {
    renderPanel();
    await screen.findByText("task-1");
    expect(screen.queryByLabelText("ID do usuário (sub)")).toBeNull();
    expect(screen.queryByLabelText("Limite")).toBeNull();
    expect(screen.queryByRole("button", { name: "Buscar" })).toBeNull();
  });

  it("refreshes once per Atualizar click after mount", async () => {
    renderPanel();
    await screen.findByText("task-1");
    fireEvent.click(refreshButton());
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    });
    expect(refreshButton().disabled).toBe(false);
  });

  it("does not refetch when re-rendered with a new token/resolveToken (mount-only dep)", async () => {
    const { rerender, onError } = renderPanel();
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    // The lifted hook survives Sheet-driven re-renders in AccountSheet;
    // identity changes in its args must not retrigger the auto-load.
    rerender(
      <TraceHarness
        token="other-token"
        resolveToken={vi.fn().mockResolvedValue("fresh-token")}
        onError={onError}
      />,
    );
    await act(async () => {});
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText("task-1")).toBeTruthy();
  });
});

describe("TracePanel token resolution (Plan 64 §D1 pattern)", () => {
  it("prefers a fresh non-empty resolveToken result", async () => {
    renderPanel({ resolveToken: vi.fn().mockResolvedValue("fresh-token") });
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledWith("fresh-token");
  });

  it("falls back to the held token when resolveToken rejects", async () => {
    renderPanel({
      resolveToken: vi.fn().mockRejectedValue(new Error("no session")),
    });
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token");
  });

  it("falls back to the held token when resolveToken yields empty", async () => {
    renderPanel({ resolveToken: vi.fn().mockResolvedValue("") });
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token");
  });
});

describe("TracePanel rendering (Plan 64 §D4 rows carried over)", () => {
  it("renders a trace row verbatim without the per-row user_id", async () => {
    const { container } = renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();

    expect(container.textContent).toContain("2026-12-13T10:00:00+00:00");
    expect(container.querySelector(".status-badge")?.textContent).toBe(
      "completed",
    );
    expect(container.textContent).toContain("Teto: 0.05 USDC");
    expect(container.textContent).toContain("Gasto: 0.01 USDC");
    expect(container.querySelector(".task-id")?.textContent).toBe("task-1");

    expect(container.querySelectorAll(".commit-chip")).toHaveLength(2);
    expect(container.textContent).toContain("Loja: ChinaStore");
    expect(container.textContent).toContain("Produto: p1");
    expect(container.textContent).toContain("Cupom: PRIMEIRA30");
    expect(container.textContent).toContain("Loja: LojasMara");
    expect(container.textContent).toContain("Cupom: sem cupom");

    expect(container.querySelectorAll(".blocked-row")).toHaveLength(2);
    expect(container.textContent).toContain("blocked: spending_cap");
    expect(container.textContent).toContain("tool: checkout");
    expect(container.textContent).toContain("required: 0.1");
    expect(container.textContent).toContain("remaining: 0.02");
    expect(container.textContent).toContain("reason: cap");
    expect(container.textContent).toContain("detail: extra-info");

    expect(container.textContent).not.toContain("row-sub-must-not-render");
  });

  it("renders nothing for empty commits/blocked in a row", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [{ ...SAMPLE_TRACE, commits: [], blocked: [] }],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(container.querySelector(".commit-list")).toBeNull();
    expect(container.querySelector(".blocked-list")).toBeNull();
  });

  it("shows exactly the empty-result copy for zero traces", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [],
      count: 0,
      limit: 20,
      user_id: "user-123",
    });
    renderPanel();
    expect(await screen.findByText("Nenhum trace encontrado")).toBeTruthy();
  });

  it("keeps stale rows when a refresh fails", async () => {
    renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();
    loadOwnTracesMock.mockRejectedValue(new ApiError(500));
    fireEvent.click(refreshButton());
    expect(await screen.findByText(GENERIC_ERROR)).toBeTruthy();
    expect(screen.getByText("task-1")).toBeTruthy();
  });
});

describe("TracePanel error taxonomy (Plan 69 §D-F)", () => {
  it("routes 401 to onError once with no local generic copy", async () => {
    loadOwnTracesMock.mockRejectedValue(new ApiError(401));
    const { onError } = renderPanel();

    await waitFor(() => {
      expect(onError).toHaveBeenCalledTimes(1);
    });
    const error = onError.mock.calls[0][0] as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(401);
    expect(document.body.textContent).not.toContain(GENERIC_ERROR);
    expect(document.body.textContent).not.toContain("Apenas administradores");
  });

  it("shows the admin-only copy locally on 403 without onError", async () => {
    loadOwnTracesMock.mockRejectedValue(new ApiError(403));
    const { onError } = renderPanel();

    expect(await screen.findByText("Apenas administradores")).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("shows joined fields copy on 422 with fields", async () => {
    loadOwnTracesMock.mockRejectedValue(new ApiError(422, ["user_id"]));
    const { onError } = renderPanel();

    expect(
      await screen.findByText("Dados inválidos: user_id."),
    ).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("shows the bare copy on 422 without fields", async () => {
    loadOwnTracesMock.mockRejectedValue(new ApiError(422, []));
    renderPanel();

    expect(await screen.findByText("Dados inválidos.")).toBeTruthy();
  });

  it.each([500, 0] as const)(
    "shows the generic copy on status %s",
    async (status) => {
      loadOwnTracesMock.mockRejectedValue(new ApiError(status));
      const { onError } = renderPanel();

      expect(await screen.findByText(GENERIC_ERROR)).toBeTruthy();
      expect(onError).not.toHaveBeenCalled();
    },
  );
});

describe("TracePanel in-flight guard (Plan 69 §D-F)", () => {
  it("disables refresh while in flight and makes one call on double click", async () => {
    let resolveFetch: (value: AdminTracesResponse) => void = () => {};
    loadOwnTracesMock.mockReturnValue(
      new Promise<AdminTracesResponse>((resolve) => {
        resolveFetch = resolve;
      }),
    );
    renderPanel();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(refreshButton().disabled).toBe(true);

    fireEvent.click(refreshButton());
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFetch(SAMPLE_RESPONSE);
    });
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(refreshButton().disabled).toBe(false);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  });
});
