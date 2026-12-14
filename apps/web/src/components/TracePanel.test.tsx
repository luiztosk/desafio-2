// @vitest-environment jsdom
// TracePanel contract (Plan 64 §D6): no fetch on mount, client-side
// validation without a call, trimmed/integer submitted args, fresh-token
// resolution with held-token fallback, verbatim row rendering, and the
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
import TracePanel from "./TracePanel";
import type { AdminTracesResponse, TraceRecordView } from "../types";

vi.mock("../apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../apiClient")>();
  return { ...actual, loadAdminTraces: vi.fn() };
});

import { ApiError, loadAdminTraces } from "../apiClient";

const loadAdminTracesMock = vi.mocked(loadAdminTraces);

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

const USER_ID_ERROR = "Informe o ID do usuário.";
const LIMIT_ERROR =
  "Limite inválido. Use um número inteiro entre 1 e 100.";
const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  loadAdminTracesMock.mockResolvedValue(SAMPLE_RESPONSE);
});

function renderPanel(
  overrides: Partial<{
    token: string;
    resolveToken: () => Promise<string>;
  }> = {},
) {
  const onError = vi.fn();
  const utils = render(
    <TracePanel token="held-token" onError={onError} {...overrides} />,
  );
  return { ...utils, onError };
}

function userIdInput(): HTMLInputElement {
  return screen.getByLabelText(
    "ID do usuário (sub)",
  ) as HTMLInputElement;
}

function limitInput(): HTMLInputElement {
  return screen.getByLabelText("Limite") as HTMLInputElement;
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Buscar" }) as HTMLButtonElement;
}

function typeUserId(value: string) {
  fireEvent.change(userIdInput(), { target: { value } });
}

function submitValidUser(value = "user-123") {
  typeUserId(value);
  fireEvent.click(submitButton());
}

describe("TracePanel mount and controls (Plan 64 §D2)", () => {
  it("makes no fetch on mount and renders the exact controls", () => {
    renderPanel();
    expect(loadAdminTracesMock).not.toHaveBeenCalled();

    const user = userIdInput();
    expect(user.id).toBe("trace-user-id");
    expect(user.getAttribute("type")).toBe("text");
    expect(user.getAttribute("autocomplete")).toBe("off");

    const limit = limitInput();
    expect(limit.id).toBe("trace-limit");
    expect(limit.getAttribute("type")).toBe("number");
    expect(limit.value).toBe("20");
    expect(limit.getAttribute("min")).toBe("1");
    expect(limit.getAttribute("max")).toBe("100");
    expect(limit.getAttribute("step")).toBe("1");
    expect(limit.getAttribute("inputmode")).toBe("numeric");

    expect(submitButton().className).toContain("btn-primary");
    expect(submitButton().disabled).toBe(false);
  });

  it("rejects blank and whitespace user_id without a call", async () => {
    renderPanel();
    fireEvent.click(submitButton());
    expect(await screen.findByText(USER_ID_ERROR)).toBeTruthy();
    expect(loadAdminTracesMock).not.toHaveBeenCalled();
    expect(userIdInput().getAttribute("aria-invalid")).toBe("true");
    expect(userIdInput().getAttribute("aria-describedby")).toBe(
      "trace-user-id-error",
    );
    expect(
      document.getElementById("trace-user-id-error")?.textContent,
    ).toBe(USER_ID_ERROR);

    typeUserId("   ");
    fireEvent.click(submitButton());
    expect(await screen.findByText(USER_ID_ERROR)).toBeTruthy();
    expect(loadAdminTracesMock).not.toHaveBeenCalled();
  });

  it("sends the default limit 20 and the trimmed user_id", async () => {
    renderPanel();
    submitValidUser("  user-123  ");
    await screen.findByText("task-1");
    expect(loadAdminTracesMock).toHaveBeenCalledTimes(1);
    expect(loadAdminTracesMock).toHaveBeenCalledWith("held-token", {
      user_id: "user-123",
      limit: 20,
    });
  });

  it.each(["0", "101", "abc", "2.5", ""])(
    "rejects limit %j without a call",
    async (value) => {
      renderPanel();
      typeUserId("user-123");
      fireEvent.change(limitInput(), { target: { value } });
      fireEvent.click(submitButton());
      expect(await screen.findByText(LIMIT_ERROR)).toBeTruthy();
      expect(loadAdminTracesMock).not.toHaveBeenCalled();
      expect(limitInput().getAttribute("aria-invalid")).toBe("true");
      expect(limitInput().getAttribute("aria-describedby")).toBe(
        "trace-limit-error",
      );
    },
  );

  it.each(["1", "100"])("sends boundary limit %s", async (value) => {
    renderPanel();
    typeUserId("user-123");
    fireEvent.change(limitInput(), { target: { value } });
    fireEvent.click(submitButton());
    await screen.findByText("task-1");
    expect(loadAdminTracesMock).toHaveBeenCalledWith("held-token", {
      user_id: "user-123",
      limit: Number(value),
    });
  });
});

describe("TracePanel token resolution (Plan 64 §D1)", () => {
  it("prefers a fresh non-empty resolveToken result", async () => {
    renderPanel({ resolveToken: vi.fn().mockResolvedValue("fresh-token") });
    submitValidUser();
    await screen.findByText("task-1");
    expect(loadAdminTracesMock).toHaveBeenCalledWith("fresh-token", {
      user_id: "user-123",
      limit: 20,
    });
  });

  it("falls back to the held token when resolveToken rejects", async () => {
    renderPanel({
      resolveToken: vi.fn().mockRejectedValue(new Error("no session")),
    });
    submitValidUser();
    await screen.findByText("task-1");
    expect(loadAdminTracesMock).toHaveBeenCalledWith("held-token", {
      user_id: "user-123",
      limit: 20,
    });
  });

  it("falls back to the held token when resolveToken yields empty", async () => {
    renderPanel({ resolveToken: vi.fn().mockResolvedValue("") });
    submitValidUser();
    await screen.findByText("task-1");
    expect(loadAdminTracesMock).toHaveBeenCalledWith("held-token", {
      user_id: "user-123",
      limit: 20,
    });
  });
});

describe("TracePanel rendering (Plan 64 §D4)", () => {
  it("renders a trace row verbatim without the per-row user_id", async () => {
    const { container } = renderPanel();
    submitValidUser();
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
    loadAdminTracesMock.mockResolvedValue({
      traces: [{ ...SAMPLE_TRACE, commits: [], blocked: [] }],
      count: 1,
      limit: 20,
      user_id: "user-123",
    });
    const { container } = renderPanel();
    submitValidUser();
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(container.querySelector(".commit-list")).toBeNull();
    expect(container.querySelector(".blocked-list")).toBeNull();
  });

  it("shows exactly the empty-result copy for zero traces", async () => {
    loadAdminTracesMock.mockResolvedValue({
      traces: [],
      count: 0,
      limit: 20,
      user_id: "user-123",
    });
    renderPanel();
    submitValidUser();
    expect(await screen.findByText("Nenhum trace encontrado")).toBeTruthy();
  });

  it("clears stale results on a new submit attempt", async () => {
    renderPanel();
    submitValidUser();
    expect(await screen.findByText("task-1")).toBeTruthy();

    typeUserId("   ");
    fireEvent.click(submitButton());
    expect(await screen.findByText(USER_ID_ERROR)).toBeTruthy();
    expect(screen.queryByText("task-1")).toBeNull();
    expect(loadAdminTracesMock).toHaveBeenCalledTimes(1);
  });
});

describe("TracePanel error taxonomy (Plan 64 §D4)", () => {
  it("routes 401 to onError once with no local generic copy", async () => {
    loadAdminTracesMock.mockRejectedValue(new ApiError(401));
    const { onError } = renderPanel();
    submitValidUser();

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
    loadAdminTracesMock.mockRejectedValue(new ApiError(403));
    const { onError } = renderPanel();
    submitValidUser();

    expect(await screen.findByText("Apenas administradores")).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("shows joined fields copy on 422 with fields", async () => {
    loadAdminTracesMock.mockRejectedValue(new ApiError(422, ["user_id"]));
    const { onError } = renderPanel();
    submitValidUser();

    expect(
      await screen.findByText("Dados inválidos: user_id."),
    ).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("shows the bare copy on 422 without fields", async () => {
    loadAdminTracesMock.mockRejectedValue(new ApiError(422, []));
    renderPanel();
    submitValidUser();

    expect(await screen.findByText("Dados inválidos.")).toBeTruthy();
  });

  it.each([500, 0] as const)(
    "shows the generic copy on status %s",
    async (status) => {
      loadAdminTracesMock.mockRejectedValue(new ApiError(status));
      const { onError } = renderPanel();
      submitValidUser();

      expect(await screen.findByText(GENERIC_ERROR)).toBeTruthy();
      expect(onError).not.toHaveBeenCalled();
    },
  );
});

describe("TracePanel in-flight guard (Plan 64 §D2)", () => {
  it("disables submit while in flight and makes one call on double submit", async () => {
    let resolveFetch: (value: AdminTracesResponse) => void = () => {};
    loadAdminTracesMock.mockReturnValue(
      new Promise<AdminTracesResponse>((resolve) => {
        resolveFetch = resolve;
      }),
    );
    renderPanel();
    typeUserId("user-123");
    fireEvent.click(submitButton());

    expect(submitButton().disabled).toBe(true);
    fireEvent.click(submitButton());
    expect(loadAdminTracesMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFetch(SAMPLE_RESPONSE);
    });
    expect(await screen.findByText("task-1")).toBeTruthy();
    expect(submitButton().disabled).toBe(false);
    expect(loadAdminTracesMock).toHaveBeenCalledTimes(1);
  });
});
