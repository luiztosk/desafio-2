// @vitest-environment jsdom
// Component tests for the bubble interface (Plan 54 P1-1/P1-2, slice C).
// Plain vitest expect + Testing Library queries; no jest-dom matchers.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ChatPanel, { createConversation, projectHistory } from "./ChatPanel";
import type { LocalConversation, LocalTurn } from "./ChatPanel";
import type { ChatResponse, HistoryEntryView, SessionDetailView } from "../types";

afterEach(() => {
  cleanup();
});

const FIXED_CREATED_AT = Date.UTC(2026, 0, 15, 12, 30, 0);

function makeResponse(
  overrides: Partial<ChatResponse> = {},
): ChatResponse {
  return {
    task_id: "task-123",
    session_id: "session-123",
    status: "completed",
    outcome: {
      text: "Resposta do agente.",
      clarification: null,
      commits: [],
      blocked: [],
    },
    ...overrides,
  };
}

function makeTurn(overrides: Partial<LocalTurn> = {}): LocalTurn {
  return {
    id: "turn-1",
    userMessage: "Olá",
    response: makeResponse(),
    failed: false,
    createdAt: FIXED_CREATED_AT,
    ...overrides,
  };
}

function makeConversation(turns: LocalTurn[] = []): LocalConversation {
  return {
    id: "conv-1",
    label: "Nova conversa",
    sessionId: null,
    status: "open",
    turns,
  };
}

function renderPanel(options: {
  turn?: LocalTurn;
  turns?: LocalTurn[];
  sending?: boolean;
} = {}) {
  const onSend = vi.fn();
  const onRetry = vi.fn();
  const onNewConversation = vi.fn();
  const conversation = makeConversation(
    options.turns ?? (options.turn ? [options.turn] : []),
  );
  const utils = render(
    <ChatPanel
      conversations={[conversation]}
      activeConversation={conversation}
      sending={options.sending ?? false}
      onSelectConversation={vi.fn()}
      onNewConversation={onNewConversation}
      onSend={onSend}
      onRetry={onRetry}
    />,
  );
  return { ...utils, onSend, onRetry, onNewConversation, conversation };
}

describe("ChatPanel bubble interface", () => {
  it("renders user text as plain text, escaping literal markup", () => {
    const payload = "<script>alert(1)</script>";
    const { container } = renderPanel({
      turn: makeTurn({ userMessage: payload }),
    });
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain(payload);
    const userBubble = container.querySelector(".bubble-user");
    expect(userBubble?.textContent).toContain(payload);
  });

  it("renders a timestamp only when createdAt is present", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const time = container.querySelector("time");
    expect(time).not.toBeNull();
    expect(time?.getAttribute("dateTime")).toBe(
      new Date(FIXED_CREATED_AT).toISOString(),
    );
  });

  it("renders no time element when createdAt is absent", () => {
    const turn = makeTurn();
    delete turn.createdAt;
    const { container } = renderPanel({ turn });
    expect(container.querySelector("time")).toBeNull();
    expect(container.textContent).toContain("Olá");
  });

  it("renders safe assistant markdown and drops raw HTML", () => {
    const text = [
      "**negrito**",
      "",
      "- item um",
      "- item dois",
      "",
      "[site](https://example.com)",
      "",
      "<script>alert(1)</script>",
      "",
      '<img src="x" onerror="alert(1)">',
    ].join("\n");
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text,
            clarification: null,
            commits: [],
            blocked: [],
          },
        }),
      }),
    });
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("strong")?.textContent).toBe("negrito");
    expect(container.querySelectorAll("li").length).toBeGreaterThanOrEqual(2);
    const link = container.querySelector(".bubble-assistant a");
    expect(link?.textContent).toBe("site");
    expect(link?.getAttribute("href")).toBe("https://example.com");
    expect(link?.getAttribute("target")).toBe("_blank");
    expect(link?.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("does not let a javascript: link through as an active href", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: "[clique](javascript:alert(1))",
            clarification: null,
            commits: [],
            blocked: [],
          },
        }),
      }),
    });
    const link = container.querySelector(".bubble-assistant a");
    // react-markdown's default urlTransform drops disallowed protocols;
    // either no anchor or an anchor without the javascript: href is safe.
    if (link !== null) {
      expect(link.getAttribute("href") ?? "").not.toContain("javascript:");
    }
  });

  it("renders commit chips verbatim with sem cupom fallback", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: "Compra concluída.",
            clarification: null,
            commits: [
              {
                store: "TiendaLibre",
                product_id: "prod-1",
                coupon_code: "PRIMEIRA30",
              },
              {
                store: "LojasMara",
                product_id: "prod-2",
                coupon_code: null,
              },
            ],
            blocked: [],
          },
        }),
      }),
    });
    expect(container.querySelectorAll(".commit-chip").length).toBe(2);
    expect(container.textContent).toContain("Loja: TiendaLibre");
    expect(container.textContent).toContain("Produto: prod-1");
    expect(container.textContent).toContain("Cupom: PRIMEIRA30");
    expect(container.textContent).toContain("Loja: LojasMara");
    expect(container.textContent).toContain("Cupom: sem cupom");
  });

  it("renders clarification markdown distinctly with its label", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          status: "clarification",
          outcome: {
            text: null,
            clarification: "Qual **produto** você quer?",
            commits: [],
            blocked: [],
          },
        }),
      }),
    });
    const callout = container.querySelector(".clarification-callout");
    expect(callout).not.toBeNull();
    expect(callout?.textContent).toContain("Esclarecimento:");
    const strongTexts = Array.from(
      callout?.querySelectorAll("strong") ?? [],
    ).map((element) => element.textContent);
    expect(strongTexts).toContain("produto");
  });

  it("renders blocked entries with verbatim labels", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: "Não foi possível concluir.",
            clarification: null,
            commits: [],
            blocked: [
              {
                blocked: "spending_cap",
                tool: "checkout",
                required: 0.1,
                remaining: 0.02,
              },
            ],
          },
        }),
      }),
    });
    expect(container.querySelector(".blocked-row")).not.toBeNull();
    expect(container.textContent).toContain("blocked: spending_cap");
    expect(container.textContent).toContain("tool: checkout");
    expect(container.textContent).toContain("required: 0.1");
    expect(container.textContent).toContain("remaining: 0.02");
  });

  it("renders unknown-shape blocked entries without hiding keys", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: "Bloqueado.",
            clarification: null,
            commits: [],
            blocked: [{ reason: "cap", detail: "extra-info" }],
          },
        }),
      }),
    });
    expect(container.textContent).toContain("reason: cap");
    expect(container.textContent).toContain("detail: extra-info");
  });

  it("preserves the cancelled badge", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: makeResponse({ status: "cancelled" }),
      }),
    });
    expect(container.textContent).toContain("Cancelada");
  });

  it("shows the pending bubble only while sending", () => {
    const idle = renderPanel({ sending: false });
    expect(idle.container.textContent).not.toContain("Pensando…");
    idle.unmount();

    const sending = renderPanel({ sending: true });
    expect(sending.container.textContent).toContain("Pensando…");
    expect(sending.container.querySelector(".bubble-thinking")).not.toBeNull();
    expect(
      sending.container.querySelector('[role="status"]'),
    ).not.toBeNull();
  });

  it("calls onSend when a suggestion chip is clicked", () => {
    const { onSend } = renderPanel();
    const prompt = "Quero comprar um produto. Por onde eu começo?";
    fireEvent.click(screen.getByRole("button", { name: prompt }));
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledWith(prompt);
  });

  it("disables suggestion chips while sending", () => {
    renderPanel({ sending: true });
    const prompt = "Olá! Como você pode me ajudar?";
    const chip = screen.getByRole("button", { name: prompt }) as HTMLButtonElement;
    expect(chip.disabled).toBe(true);
  });

  it("shows the error bubble and calls onRetry with the turn id", () => {
    const { container, onRetry } = renderPanel({
      turn: makeTurn({ response: null, failed: true }),
    });
    expect(container.querySelector(".bubble-error")).not.toBeNull();
    expect(container.textContent).toContain(
      "Não foi possível enviar sua mensagem.",
    );
    const retry = screen.getByRole("button", { name: "Tentar novamente" });
    fireEvent.click(retry);
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onRetry).toHaveBeenCalledWith("turn-1");
  });

  // Plan 63 §20 pin 5: poll-terminal copy wins over the default bubble
  // copy only when failureMessage is present.
  it("renders failureMessage instead of the default error copy when present", () => {
    const { container } = renderPanel({
      turn: makeTurn({
        response: null,
        failed: true,
        failureMessage:
          "Algo deu errado ao concluir sua mensagem. Tente novamente.",
      }),
    });
    expect(container.querySelector(".bubble-error")).not.toBeNull();
    expect(container.textContent).toContain(
      "Algo deu errado ao concluir sua mensagem. Tente novamente.",
    );
    expect(container.textContent).not.toContain(
      "Não foi possível enviar sua mensagem.",
    );
  });

  it("keeps the persisted conversation copy", () => {
    const { container } = renderPanel();
    expect(container.textContent).toContain(
      "Suas conversas são salvas na sua conta e voltam quando você entrar novamente.",
    );
  });

  it("keeps the transcript as a polite live region", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const transcript = container.querySelector(".transcript");
    expect(transcript?.getAttribute("aria-live")).toBe("polite");
  });

  it("labels user and assistant bubbles for assistive tech", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    expect(container.querySelector('[aria-label="Você"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="Agente"]')).not.toBeNull();
  });

  // Plan 71 §D3/§D6: "Nova conversa" dedupe — the canonical action is the
  // only button with that exact accessible name, history items are
  // distinctly labelled and classed, and the empty label changed.
  it("has exactly one button with accessible name Nova conversa", () => {
    renderPanel();
    expect(
      screen.getAllByRole("button", { name: "Nova conversa" }),
    ).toHaveLength(1);
  });

  it("labels conversation list items as Abrir conversa with the item class", () => {
    renderPanel();
    const item = screen.getByRole("button", {
      name: "Abrir conversa: Nova conversa",
    });
    expect(item.className).toContain("conversation-item");
    expect(
      (item.getAttribute("aria-label") ?? "").startsWith("Abrir conversa:"),
    ).toBe(true);
  });

  it("marks closed conversation items as encerrada in the accessible name", () => {
    const closed: LocalConversation = {
      ...makeConversation(),
      id: "conv-closed",
      status: "closed",
    };
    render(
      <ChatPanel
        conversations={[closed]}
        activeConversation={closed}
        sending={false}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    const item = screen.getByRole("button", {
      name: "Abrir conversa: Nova conversa (encerrada)",
    });
    expect(item.className).toContain("conversation-item");
    expect(item.textContent).toContain("(encerrada)");
  });

  it("styles the canonical Nova conversa button as primary", () => {
    renderPanel();
    const canonical = screen.getByRole("button", { name: "Nova conversa" });
    expect(canonical.className).toContain("btn-primary");
    expect(canonical.className).toContain("conversation-new-button");
  });

  it("wires Nova conversa as type=button calling onNewConversation", () => {
    const { onNewConversation } = renderPanel();
    const canonical = screen.getByRole("button", { name: "Nova conversa" });
    expect(canonical.getAttribute("type")).toBe("button");
    fireEvent.click(canonical);
    expect(onNewConversation).toHaveBeenCalledTimes(1);
  });

  it("defaults a new conversation label to Sem mensagens ainda", () => {
    expect(createConversation().label).toBe("Sem mensagens ainda");
  });

  it("renders a turn user and assistant text in the transcript", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    expect(container.textContent).toContain("Olá");
    expect(container.textContent).toContain("Resposta do agente.");
  });
});

describe("projectHistory restore pairing (Plan 69 §D-E)", () => {
  const detail = (history: HistoryEntryView[]): SessionDetailView => ({
    session_id: "sess-1",
    title: "t",
    created_at: "2026-12-14T09:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
    agent_state: {},
    history,
  });

  it("pairs enriched entries and defaults legacy entries", () => {
    const turns = projectHistory(
      detail([
        { role: "user", content: "primeira" },
        {
          role: "assistant",
          content: null,
          status: "clarification",
          clarification: "Qual produto?",
          task_id: "task-1",
          commits: [
            { store: "TiendaLibre", product_id: "p1", coupon_code: null },
          ],
          blocked: [{ blocked: "budget", tool: "checkout" }],
        },
        { role: "user", content: "legada" },
        { role: "assistant", content: "resposta antiga" },
      ]),
    );
    expect(turns).toHaveLength(2);
    expect(turns[0].userMessage).toBe("primeira");
    expect(turns[0].response).toEqual({
      task_id: "task-1",
      session_id: "sess-1",
      status: "clarification",
      outcome: {
        text: null,
        clarification: "Qual produto?",
        commits: [{ store: "TiendaLibre", product_id: "p1", coupon_code: null }],
        blocked: [{ blocked: "budget", tool: "checkout" }],
      },
    });
    expect(turns[0].createdAt).toBeUndefined();
    expect(turns[1].response).toEqual({
      task_id: "",
      session_id: "sess-1",
      status: "completed",
      outcome: {
        text: "resposta antiga",
        clarification: null,
        commits: [],
        blocked: [],
      },
    });
  });

  it("collapses consecutive users and flushes a trailing user", () => {
    const turns = projectHistory(
      detail([
        { role: "user", content: "perdida" },
        { role: "user", content: "vale a última" },
        { role: "assistant", content: "ok", status: "weird" },
        { role: "user", content: "sem resposta" },
      ]),
    );
    expect(turns).toHaveLength(2);
    expect(turns[0].userMessage).toBe("vale a última");
    expect(turns[0].response?.status).toBe("completed");
    expect(turns[1]).toMatchObject({
      userMessage: "sem resposta",
      response: null,
      failed: false,
    });
  });

  it("skips orphan assistant entries with no pending user", () => {
    const turns = projectHistory(
      detail([
        { role: "assistant", content: "órfã" },
        { role: "user", content: "oi" },
      ]),
    );
    expect(turns).toHaveLength(1);
    expect(turns[0].userMessage).toBe("oi");
    expect(turns[0].response).toBeNull();
  });
});
