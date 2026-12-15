// @vitest-environment jsdom
// Own-traces split-pane contract (Plan 80 FE-2, ACC-118/119/120/121):
// the App-owned hook never auto-loads on mount — opening the split
// loads fresh, a closed split fetches nothing, and the circular
// "Atualizar traces" button forces a reload with an in-flight guard
// keeping stale rows. Error taxonomy (401/403/422/generic), token
// resolution, and verbatim row rendering are preserved from Plan 69.

import { useEffect, useState } from "react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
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
import type { LocalTurn } from "./ChatPanel";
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

const ENRICHED_TRACE: TraceRecordView = {
  ...SAMPLE_TRACE,
  task_id: "task-enriched",
  spend_total_usdc: 999,
  tool_calls: [
    {
      seq: 1,
      tool: "product_catalog",
      kind: "free",
      outcome: "done",
      spend_usdc: 0,
    },
    {
      seq: 2,
      tool: "aggregator_coupons",
      kind: "paid",
      outcome: "done",
      spend_usdc: 0.25,
      params: { store: "LojaX" },
      result: "seller-answer",
    },
    {
      seq: 3,
      tool: "store_applicable_coupons",
      kind: "paid",
      outcome: "done",
      spend_usdc: 0.5,
    },
    {
      seq: 4,
      tool: "shipping_quotes",
      kind: "paid",
      outcome: "blocked",
      spend_usdc: 0,
    },
    {
      seq: 5,
      tool: "clear_product_lock",
      kind: "free",
      outcome: "blocked",
      spend_usdc: 0,
    },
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

// Plan 80 FE-2 harness: composes hook + presentational pane exactly
// as App does. With autoOpen the harness simulates the split opening
// (fresh load); without it, the split stays closed until the harness
// open control is activated (ACC-120 closed = no fetch).
function TraceHarness(props: {
  token: string;
  resolveToken?: () => Promise<string>;
  onError: (error: ApiError) => void;
  turns?: readonly LocalTurn[];
  autoOpen?: boolean;
  sessionId?: string | null;
}) {
  const state = useTracesState({
    token: props.token,
    resolveToken: props.resolveToken,
    onError: props.onError,
    sessionId: props.sessionId,
  });
  const [open, setOpen] = useState(props.autoOpen ?? false);
  const loadTraces = state.loadTraces;
  // Simulate App's open-driven fresh load (mount of the open split).
  useEffect(() => {
    if (props.autoOpen) {
      void loadTraces();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!open) {
    return (
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          void loadTraces();
        }}
      >
        Abrir traces
      </button>
    );
  }
  return <TracePanel state={state} turns={props.turns ?? []} />;
}

function renderPanel(
  overrides: Partial<{
    token: string;
    resolveToken: () => Promise<string>;
    turns: readonly LocalTurn[];
    autoOpen: boolean;
    sessionId: string | null;
  }> = {},
) {
  const onError = vi.fn();
  const utils = render(
    <TraceHarness token="held-token" onError={onError} autoOpen {...overrides} />,
  );
  return { ...utils, onError };
}

function refreshButton(): HTMLButtonElement {
  return screen.getByRole("button", {
    name: "Atualizar traces",
  }) as HTMLButtonElement;
}

function disclosureButton(taskId: string): HTMLButtonElement {
  return screen.getByRole("button", {
    name: new RegExp(taskId),
  }) as HTMLButtonElement;
}

describe("TracePanel open-driven load (Plan 80 FE-2, ACC-120)", () => {
  it("fetches nothing while the split is closed, loads fresh on open", async () => {
    renderPanel({ autoOpen: false });
    await act(async () => {});
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Abrir traces" }));
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", undefined);
  });

  it("renders no user_id or limit inputs", async () => {
    renderPanel();
    await screen.findByText("task-1");
    expect(screen.queryByLabelText("ID do usuário (sub)")).toBeNull();
    expect(screen.queryByLabelText("Limite")).toBeNull();
    expect(screen.queryByRole("button", { name: "Buscar" })).toBeNull();
  });

  it("refreshes once per Atualizar traces click after open", async () => {
    renderPanel();
    await screen.findByText("task-1");
    fireEvent.click(refreshButton());
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    });
    expect(refreshButton().disabled).toBe(false);
  });

  it("does not refetch when re-rendered with a new token/resolveToken", async () => {
    const { rerender, onError } = renderPanel();
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    rerender(
      <TraceHarness
        token="other-token"
        resolveToken={vi.fn().mockResolvedValue("fresh-token")}
        onError={onError}
        autoOpen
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
    expect(loadOwnTracesMock).toHaveBeenCalledWith("fresh-token", undefined);
  });

  it("falls back to the held token when resolveToken rejects", async () => {
    renderPanel({
      resolveToken: vi.fn().mockRejectedValue(new Error("no session")),
    });
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", undefined);
  });

  it("falls back to the held token when resolveToken yields empty", async () => {
    renderPanel({ resolveToken: vi.fn().mockResolvedValue("") });
    await screen.findByText("task-1");
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", undefined);
  });
});

describe("TracePanel rendering (ACC-121 pre-enrichment + ACC-118)", () => {
  it("renders a pre-enrichment row verbatim with the Gasto fallback and no chips", async () => {
    const { container } = renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();

    expect(container.textContent).toContain("2026-12-13T10:00:00+00:00");
    expect(container.querySelector(".status-badge")?.textContent).toBe(
      "completed",
    );
    // ACC-121 principal resolution: tool_calls absent -> String(spend_total).
    expect(container.textContent).toContain("Gasto do turno: 0.01 USDC");
    expect(container.textContent).not.toContain("Teto:");
    expect(container.querySelector(".task-id")?.textContent).toBe("task-1");
    expect(container.querySelectorAll(".tool-chip")).toHaveLength(0);
    expect(container.textContent).not.toContain("row-sub-must-not-render");
    expect(container.textContent).not.toContain(GENERIC_ERROR);
  });

  it("renders commits/blocked inside the expansion for a pre-enrichment trace", async () => {
    const { container } = renderPanel();
    await screen.findByText("task-1");
    expect(container.querySelector(".commit-chip")).toBeNull();

    fireEvent.click(disclosureButton("task-1"));
    const expansion = container.querySelector(".trace-expansion");
    expect(expansion?.textContent).toContain(
      "Mensagem não carregada nesta conversa.",
    );
    expect(expansion?.querySelectorAll(".commit-chip")).toHaveLength(2);
    expect(expansion?.textContent).toContain("Loja: ChinaStore");
    expect(expansion?.textContent).toContain("Produto: p1");
    expect(expansion?.textContent).toContain("Cupom: PRIMEIRA30");
    expect(expansion?.textContent).toContain("Cupom: sem cupom");
    expect(expansion?.querySelectorAll(".blocked-row")).toHaveLength(2);
    expect(expansion?.textContent).toContain("blocked: spending_cap");
    expect(expansion?.textContent).toContain("tool: checkout");
    expect(expansion?.textContent).toContain("required: 0.1");
    expect(expansion?.textContent).toContain("remaining: 0.02");
    expect(expansion?.textContent).toContain("reason: cap");
    expect(expansion?.textContent).toContain("detail: extra-info");
  });

  it("renders nothing for empty commits/blocked in an expanded row", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [{ ...SAMPLE_TRACE, commits: [], blocked: [] }],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    await screen.findByText("task-1");
    fireEvent.click(disclosureButton("task-1"));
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
    expect(await screen.findByText("Nenhum trace nesta conversa ainda")).toBeTruthy();
  });

  it("keeps stale rows when a refresh fails", async () => {
    renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();
    loadOwnTracesMock.mockRejectedValue(new ApiError(500));
    fireEvent.click(refreshButton());
    expect(await screen.findByText(GENERIC_ERROR)).toBeTruthy();
    expect(screen.getByText("task-1")).toBeTruthy();
  });

  it("sums done paid spends for Gasto do turno and colors chips (ACC-118)", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [ENRICHED_TRACE],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    expect(await screen.findByText("task-enriched")).toBeTruthy();

    // Sum rule: 0.25 + 0.5 = 0.75 exactly; the 999 total and blocked
    // spends never contribute, and no cap/total line renders.
    expect(container.textContent).toContain("Gasto do turno: 0.75 USDC");
    expect(container.textContent).not.toContain("Teto:");
    expect(container.textContent).not.toContain("999");

    const chips = Array.from(container.querySelectorAll(".tool-chip"));
    expect(chips).toHaveLength(5);
    expect(chips[0].className).toContain("tool-chip--free");
    expect(chips[0].textContent).toBe("product_catalog");
    expect(chips[0].getAttribute("aria-label")).toBe(
      "product_catalog — grátis",
    );
    expect(chips[1].className).toContain("tool-chip--paid");
    expect(chips[1].textContent).toBe("aggregator_coupons 0.25 USDC");
    expect(chips[1].getAttribute("aria-label")).toBe(
      "aggregator_coupons — pago",
    );
    expect(chips[2].className).toContain("tool-chip--paid");
    expect(chips[2].textContent).toBe("store_applicable_coupons 0.5 USDC");
    // Blocked paid chip: red class, shows its shipped 0 spend.
    expect(chips[3].className).toContain("tool-chip--blocked");
    expect(chips[3].textContent).toBe("shipping_quotes 0 USDC");
    expect(chips[3].getAttribute("aria-label")).toBe(
      "shipping_quotes — bloqueado",
    );
    // Blocked free chip: red overrides green, no amount.
    expect(chips[4].className).toContain("tool-chip--blocked");
    expect(chips[4].className).not.toContain("tool-chip--free");
    expect(chips[4].textContent).toBe("clear_product_lock");
    expect(chips[4].getAttribute("aria-label")).toBe(
      "clear_product_lock — bloqueado",
    );
  });

  it("shows bounded params/result detail inside the expansion (ACC-118)", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [ENRICHED_TRACE],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    await screen.findByText("task-enriched");
    fireEvent.click(disclosureButton("task-enriched"));
    const expansion = container.querySelector(".trace-expansion");
    expect(expansion?.textContent).toContain("store: LojaX");
    expect(expansion?.textContent).toContain("seller-answer");
  });

  it("treats a present empty tool_calls as a zero sum with no chips (ACC-118/121)", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [{ ...SAMPLE_TRACE, tool_calls: [] }],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(container.textContent).toContain("Gasto do turno: 0 USDC");
    expect(container.querySelectorAll(".tool-chip")).toHaveLength(0);
  });

  it("sums only done paid spends with no rounding, distinct fallback (ACC-118/121 mutant pins)", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [
        {
          ...SAMPLE_TRACE,
          task_id: "task-discrim",
          spend_total_usdc: 999,
          tool_calls: [
            { seq: 1, tool: "free_tool", kind: "free", outcome: "done", spend_usdc: 0.99 },
            { seq: 2, tool: "paid_a", kind: "paid", outcome: "done", spend_usdc: 0.1 },
            { seq: 3, tool: "paid_b", kind: "paid", outcome: "done", spend_usdc: 0.2 },
            { seq: 4, tool: "paid_blocked", kind: "paid", outcome: "blocked", spend_usdc: 0.99 },
            { seq: 5, tool: "free_blocked", kind: "free", outcome: "blocked", spend_usdc: 0.99 },
          ],
        },
        {
          ...SAMPLE_TRACE,
          task_id: "task-fallback",
          spend_total_usdc: 0.123456789,
        },
      ],
      count: 2,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    expect(await screen.findByText("task-discrim")).toBeTruthy();
    expect(await screen.findByText("task-fallback")).toBeTruthy();
    // 0.1 + 0.2 in plain JS accumulation; the free-done and blocked
    // spends never contribute and the 999 record total never renders.
    expect(container.textContent).toContain(
      "Gasto do turno: 0.30000000000000004 USDC",
    );
    expect(container.textContent).not.toContain("Gasto do turno: 0.30 USDC");
    expect(container.textContent).not.toContain("999");
    // Absent tool_calls falls back to String(spend_total_usdc), unrounded.
    expect(container.textContent).toContain(
      "Gasto do turno: 0.123456789 USDC",
    );
  });
});

describe("TracePanel expansion joins by task_id (ACC-119)", () => {
  const MATCHED_TURN: LocalTurn = {
    id: "turn-1",
    userMessage: "<b>literal</b> quero um fone",
    response: {
      task_id: "task-1",
      session_id: "sess-1",
      status: "completed",
      outcome: {
        text: "**negrito** resposta",
        clarification: null,
        commits: [
          { store: "TiendaLibre", product_id: "prod-1", coupon_code: "PRIMEIRA30" },
        ],
        blocked: [
          {
            blocked: "spending_cap",
            tool: "checkout",
            required: 0.1,
            remaining: 0.02,
          },
        ],
      },
    },
    failed: false,
    taskId: "task-1",
  };

  it("expands to the joined user plain text and assistant markdown without duplicating commits/blocked", async () => {
    const { container } = renderPanel({ turns: [MATCHED_TURN] });
    await screen.findByText("task-1");
    const toggle = disclosureButton("task-1");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const expansion = container.querySelector(".trace-expansion");
    // ACC-119: expanded content sits inside its own horizontal-scroll
    // frame, so wide content never widens pane/grid/page.
    const scrollFrame = expansion?.querySelector(".trace-expansion-scroll");
    expect(scrollFrame).not.toBeNull();
    expect(scrollFrame?.querySelector(".commit-chip")).not.toBeNull();
    expect(expansion?.textContent).toContain("Você");
    // Literal user text: present as text, never parsed into elements.
    expect(expansion?.textContent).toContain("<b>literal</b> quero um fone");
    expect(expansion?.querySelector("b")).toBeNull();
    // Assistant reply goes through the markdown path.
    expect(expansion?.querySelector("strong")?.textContent).toBe("negrito");
    // Commits/blocked exactly once (TurnOutcomeView path, no trace dup).
    expect(expansion?.querySelectorAll(".commit-chip")).toHaveLength(1);
    expect(expansion?.querySelectorAll(".blocked-row")).toHaveLength(1);
    expect(expansion?.textContent).toContain("Loja: TiendaLibre");
    expect(expansion?.textContent).not.toContain(
      "Mensagem não carregada nesta conversa.",
    );

    // Collapse never refetches.
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(container.querySelector(".trace-expansion")).toBeNull();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  });

  it("shows only the user text plus trace lists when the matched turn has no response", async () => {
    const pendingTurn: LocalTurn = {
      id: "turn-2",
      userMessage: "mensagem pendente",
      response: null,
      failed: true,
      taskId: "task-1",
    };
    const { container } = renderPanel({ turns: [pendingTurn] });
    await screen.findByText("task-1");
    fireEvent.click(disclosureButton("task-1"));
    const expansion = container.querySelector(".trace-expansion");
    expect(expansion?.textContent).toContain("Você");
    expect(expansion?.textContent).toContain("mensagem pendente");
    expect(expansion?.querySelectorAll(".commit-chip")).toHaveLength(2);
    expect(expansion?.querySelectorAll(".blocked-row")).toHaveLength(2);
    expect(expansion?.querySelector("strong")).toBeNull();
    expect(expansion?.textContent).not.toContain(
      "Mensagem não carregada nesta conversa.",
    );
  });

  it("joins a history-shaped turn (no taskId, response task_id) by the fallback leg (ACC-119)", async () => {
    const historyTurn: LocalTurn = {
      id: "turn-hist",
      userMessage: "mensagem do histórico",
      failed: false,
      response: {
        task_id: "task-1",
        session_id: "sess-1",
        status: "completed",
        outcome: {
          text: "**resp hist**",
          clarification: null,
          commits: [
            { store: "TiendaLibre", product_id: "prod-1", coupon_code: "PRIMEIRA30" },
          ],
          blocked: [],
        },
      },
    };
    const { container } = renderPanel({ turns: [historyTurn] });
    await screen.findByText("task-1");
    fireEvent.click(disclosureButton("task-1"));
    const expansion = container.querySelector(".trace-expansion");
    expect(expansion?.textContent).toContain("Você");
    expect(expansion?.textContent).toContain("mensagem do histórico");
    expect(expansion?.querySelector("strong")?.textContent).toBe("resp hist");
    expect(expansion?.querySelectorAll(".commit-chip")).toHaveLength(1);
    expect(expansion?.textContent).not.toContain(
      "Mensagem não carregada nesta conversa.",
    );
  });

  it("keeps markdown/HTML user syntax literal with no child elements (ACC-119)", async () => {
    const mdTurn: LocalTurn = {
      id: "turn-md",
      userMessage: "<b>Olá</b> **negrito**",
      response: null,
      failed: true,
      taskId: "task-1",
    };
    const { container } = renderPanel({ turns: [mdTurn] });
    await screen.findByText("task-1");
    fireEvent.click(disclosureButton("task-1"));
    const label = container.querySelector(".trace-user-label");
    const userSpan = label?.querySelectorAll("span")[1];
    expect(userSpan?.textContent).toBe("<b>Olá</b> **negrito**");
    expect(userSpan?.querySelectorAll("*")).toHaveLength(0);
    expect(label?.querySelector("b")).toBeNull();
    expect(label?.querySelector("strong")).toBeNull();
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

describe("TracePanel in-flight guard (Plan 69 §D-F, ACC-120)", () => {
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

  it("guards direct concurrent loadTraces calls with exactly one fetch (ACC-120)", async () => {
    let resolveFetch: (value: AdminTracesResponse) => void = () => {};
    loadOwnTracesMock.mockReturnValue(
      new Promise<AdminTracesResponse>((resolve) => {
        resolveFetch = resolve;
      }),
    );
    let triggerLoad: () => Promise<void> = async () => {};
    function GuardHarness() {
      const state = useTracesState({
        token: "held-token",
        onError: vi.fn(),
      });
      triggerLoad = state.loadTraces;
      return null;
    }
    render(<GuardHarness />);
    await act(async () => {
      void triggerLoad();
      void triggerLoad();
    });
    // The submittingRef guard (not the DOM disabled state) drops the
    // second concurrent call.
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      resolveFetch(SAMPLE_RESPONSE);
    });
    await act(async () => {});
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  });
});

describe("TracePanel session filter (slice/traces-session-filter)", () => {
  const EMPTY_COPY = "Nenhum trace nesta conversa ainda";

  function responseWith(taskId: string): AdminTracesResponse {
    return {
      ...SAMPLE_RESPONSE,
      traces: [{ ...SAMPLE_TRACE, task_id: taskId }],
    };
  }

  it("fetches with the exact sessionId when one is given", async () => {
    renderPanel({ sessionId: "sess-1" });
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", "sess-1");
  });

  it("clears stale rows on session switch and refreshes with the new sessionId", async () => {
    const { rerender, onError } = renderPanel({ sessionId: "sess-1" });
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", "sess-1");

    rerender(
      <TraceHarness
        token="held-token"
        onError={onError}
        autoOpen
        sessionId="sess-2"
      />,
    );
    // Slate clear: previous conversation rows are gone immediately.
    expect(screen.queryByText("task-1")).toBeNull();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    fireEvent.click(refreshButton());
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    });
    expect(loadOwnTracesMock).toHaveBeenLastCalledWith("held-token", "sess-2");
    expect(await screen.findByText("task-1")).toBeTruthy();
  });

  it("null sessionId short-circuits: no fetch, empty copy, refresh stays fetch-free", async () => {
    renderPanel({ sessionId: null });
    expect(await screen.findByText(EMPTY_COPY)).toBeTruthy();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();

    fireEvent.click(refreshButton());
    await act(async () => {});
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
    expect(screen.getByText(EMPTY_COPY)).toBeTruthy();
  });

  it("blank sessionId short-circuits like null", async () => {
    renderPanel({ sessionId: "   " });
    expect(await screen.findByText(EMPTY_COPY)).toBeTruthy();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
  });

  it("discards a stale in-flight response after switch and auto-retries the new session", async () => {
    const resolvers: Array<(value: AdminTracesResponse) => void> = [];
    loadOwnTracesMock.mockImplementation(
      () =>
        new Promise<AdminTracesResponse>((resolve) => {
          resolvers.push(resolve);
        }),
    );
    const { rerender, onError } = renderPanel({ sessionId: "sess-1" });
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    });
    expect(loadOwnTracesMock).toHaveBeenCalledWith("held-token", "sess-1");

    rerender(
      <TraceHarness
        token="held-token"
        onError={onError}
        autoOpen
        sessionId="sess-2"
      />,
    );
    await act(async () => {
      resolvers[0](responseWith("task-sess-1"));
    });
    // Stale sess-1 rows were discarded, never rendered.
    expect(screen.queryByText("task-sess-1")).toBeNull();
    // The finally-retry automatically refetches for sess-2.
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    });
    expect(loadOwnTracesMock).toHaveBeenLastCalledWith("held-token", "sess-2");

    await act(async () => {
      resolvers[1](responseWith("task-sess-2"));
    });
    expect(await screen.findByText("task-sess-2")).toBeTruthy();
    expect(screen.queryByText("task-sess-1")).toBeNull();
  });

  it("discards a stale in-flight error after switch and shows only the new session outcome", async () => {
    const resolvers: Array<(value: AdminTracesResponse) => void> = [];
    const rejecters: Array<(error: unknown) => void> = [];
    loadOwnTracesMock.mockImplementation(
      () =>
        new Promise<AdminTracesResponse>((resolve, reject) => {
          resolvers.push(resolve);
          rejecters.push(reject);
        }),
    );
    const { rerender, onError } = renderPanel({ sessionId: "sess-1" });
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    });

    rerender(
      <TraceHarness
        token="held-token"
        onError={onError}
        autoOpen
        sessionId="sess-2"
      />,
    );
    await act(async () => {
      rejecters[0](new ApiError(500));
    });
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    });
    expect(loadOwnTracesMock).toHaveBeenLastCalledWith("held-token", "sess-2");
    // The stale sess-1 failure must not surface on the sess-2 slate.
    expect(screen.queryByText(GENERIC_ERROR)).toBeNull();

    await act(async () => {
      resolvers[1](responseWith("task-sess-2"));
    });
    expect(await screen.findByText("task-sess-2")).toBeTruthy();
    expect(screen.queryByText(GENERIC_ERROR)).toBeNull();
    expect(onError).not.toHaveBeenCalled();
  });
});

describe("TracePanel split CSS pins (Plan 80 FE-2)", () => {
  // jsdom rewrites import.meta.url to http, so resolve from cwd
  // (vitest runs with apps/web as the working directory).
  const stylesCss = readFileSync(
    join(process.cwd(), "src/styles.css"),
    "utf8",
  );
  const panelSource = readFileSync(
    join(process.cwd(), "src/components/TracePanel.tsx"),
    "utf8",
  );

  it("pins the 57/43 desktop grid and the stacked mobile form", () => {
    expect(stylesCss).toContain("grid-template-columns: 4fr 3fr");
    expect(stylesCss).toContain("@media (max-width: 767px)");
    expect(stylesCss).toContain("45dvh");
    expect(stylesCss).toContain("minmax(0, 1fr)");
  });

  it("pins the mobile loop-back scroller rules inside the <=767px split block", () => {
    const mediaStart = stylesCss.indexOf("@media (max-width: 767px)");
    expect(mediaStart).toBeGreaterThan(-1);
    const afterMedia = stylesCss.slice(mediaStart);
    const nextMedia = afterMedia.indexOf("@media (max-width: 900px)");
    const mobileBlock =
      nextMedia === -1 ? afterMedia : afterMedia.slice(0, nextMedia);
    expect(mobileBlock).toContain(
      ".app-main--split .conversation-nav {\n    display: none;\n  }",
    );
    expect(mobileBlock).toContain(
      '.app-main--split .transcript [data-slot="message-scroller"] {\n    flex: 1;\n    min-height: 0;\n  }',
    );
    expect(mobileBlock).toContain(
      ".app-main--split .composer {\n    flex: none;\n  }",
    );
  });

  it("pins chip colors to existing semantic tokens only", () => {
    expect(stylesCss).toContain("var(--state-verified-surface)");
    expect(stylesCss).toContain("var(--state-verified)");
    expect(stylesCss).toContain("var(--warning-surface)");
    expect(stylesCss).toContain("var(--warning-border)");
    expect(stylesCss).toContain("var(--danger-surface)");
    expect(stylesCss).toContain("var(--danger)");
    expect(stylesCss).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(stylesCss).not.toContain("oklch(");
  });

  it("carries no Teto line in the pane source", () => {
    expect(panelSource).not.toContain("Teto:");
    expect(panelSource).toContain("Atualizar traces");
  });

  // ACC-119 independent horizontal scroll: jsdom has no layout, so the
  // scroll-frame and chain rules are pinned at file level. Selector
  // extraction uses the space-brace form so `.trace-expansion {` never
  // collides with `.trace-expansion-scroll {`.
  function ruleBlock(selector: string): string {
    const start = stylesCss.indexOf(`${selector} {`);
    expect(start, selector).toBeGreaterThan(-1);
    const end = stylesCss.indexOf("}", start);
    return stylesCss.slice(start, end);
  }

  it("pins the expansion scroll frame", () => {
    const block = ruleBlock(".trace-expansion-scroll");
    expect(block).toContain("overflow-x: auto");
    expect(block).toContain("min-width: 0");
    expect(block).toContain("max-width: 100%");
  });

  it("pins min-width: 0 along the trace chain and the pane backstop", () => {
    for (const selector of [
      ".trace-list",
      ".trace-row",
      ".trace-expansion",
      ".tool-call-detail",
    ]) {
      expect(ruleBlock(selector), selector).toContain("min-width: 0");
    }
    // First `.traces-pane {` occurrence is the desktop rule (the
    // <=767px block re-declares it later).
    const pane = ruleBlock(".traces-pane");
    expect(pane).toContain("overflow-x: hidden");
    expect(pane).toContain("min-width: 0");
  });

  it("pins long mono tool-call detail to wrap instead of forcing width", () => {
    expect(ruleBlock(".tool-call-detail")).toContain(
      "overflow-wrap: anywhere",
    );
  });

  it("pins the split-open shell margin recovery on desktop", () => {
    const media767Start = stylesCss.indexOf("@media (max-width: 767px)");
    expect(media767Start).toBeGreaterThan(-1);
    expect(
      stylesCss.indexOf(".app-shell:has(> .app-main--split)"),
    ).toBeLessThan(media767Start);
    const splitShell = ruleBlock(".app-shell:has(> .app-main--split)");
    expect(splitShell).toContain("max-width: none");
    expect(splitShell).toContain("padding-inline: calc(var(--space-md) * 0.25)");
  });

  it("pins the split-open shell margin recovery inside the 900px block", () => {
    const mediaStart = stylesCss.indexOf("@media (max-width: 900px)");
    expect(mediaStart).toBeGreaterThan(-1);
    const block900 = stylesCss.slice(mediaStart);
    expect(block900).toContain(".app-shell:has(> .app-main--split)");
    expect(block900).toContain(
      "padding-inline: calc(var(--space-sm) * 0.25)",
    );
  });

  it("pins closed-split shell margins unchanged and the :has() scope count", () => {
    const baseShell = ruleBlock(".app-shell");
    expect(baseShell).toContain("max-width: 1440px");
    expect(baseShell).not.toContain("max-width: none");
    expect(baseShell).toContain("padding: var(--space-md)");
    const mediaStart = stylesCss.indexOf("@media (max-width: 900px)");
    expect(mediaStart).toBeGreaterThan(-1);
    expect(stylesCss.slice(mediaStart)).toContain(
      ".app-shell {\n    padding: var(--space-sm);",
    );
    expect(stylesCss.split(":has(> .app-main--split)").length - 1).toBe(2);
  });
});
