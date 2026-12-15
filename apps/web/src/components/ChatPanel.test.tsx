// @vitest-environment jsdom
// Component tests for the bubble interface (Plan 54 P1-1/P1-2, slice C).
// Plain vitest expect + Testing Library queries; no jest-dom matchers.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ChatPanel, { createConversation, projectHistory } from "./ChatPanel";
import type { LocalConversation, LocalTurn } from "./ChatPanel";
import type { ChatResponse, HistoryEntryView, SessionDetailView } from "../types";
import { installMessageScrollerTestStubs } from "../test/messageScrollerStubs";

installMessageScrollerTestStubs();

afterEach(() => {
  cleanup();
  Object.defineProperty(navigator, "clipboard", {
    value: undefined,
    configurable: true,
  });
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

function makeConversation(
  turns: LocalTurn[] = [],
  sessionId: string | null = null,
): LocalConversation {
  return {
    id: "conv-1",
    label: "Nova conversa",
    sessionId,
    status: "open",
    turns,
  };
}

function renderPanel(options: {
  turn?: LocalTurn;
  turns?: LocalTurn[];
  sending?: boolean;
  thinkingStatusText?: string;
  sessionId?: string | null;
} = {}) {
  const onSend = vi.fn();
  const onRetry = vi.fn();
  const onNewConversation = vi.fn();
  const conversation = makeConversation(
    options.turns ?? (options.turn ? [options.turn] : []),
    options.sessionId ?? null,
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
      thinkingStatusText={options.thinkingStatusText}
    />,
  );
  return { ...utils, onSend, onRetry, onNewConversation, conversation };
}

describe("ChatPanel bubble interface", () => {
  it("ACC-108: renders user text as plain text in a muted end-aligned bubble", () => {
    const payload = "<script>alert(1)</script>";
    const { container } = renderPanel({
      turn: makeTurn({ userMessage: payload }),
    });
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain(payload);
    const userBubble = container.querySelector(
      '[data-slot="bubble"][data-variant="muted"]',
    );
    expect(userBubble?.textContent).toContain(payload);
    expect(userBubble?.getAttribute("data-align")).toBe("end");
    const userMessage = container.querySelector(
      '[data-slot="message"][aria-label="Você"]',
    );
    expect(userMessage?.getAttribute("data-align")).toBe("end");
    expect(userMessage?.querySelector(".avatar")?.textContent).toBe("V");
    expect(userBubble?.textContent).toContain("Você");
    expect(
      userBubble?.querySelector('[data-slot="bubble-content"]'),
    ).not.toBeNull();
  });

  // ACC-108 literal: markdown/HTML syntax in user text stays literal —
  // a markdown-rendering mutant would build <b>/<strong> elements and
  // drop the "**" markers while still containing the words.
  it("ACC-108: user markdown syntax stays literal plain text (no elements built)", () => {
    const payload = "<b>Olá</b> **negrito**";
    const { container } = renderPanel({
      turn: makeTurn({ userMessage: payload }),
    });
    const bubbleText = container.querySelector(".bubble-text");
    expect(bubbleText?.textContent).toBe(payload);
    expect(bubbleText?.querySelectorAll("*")).toHaveLength(0);
    expect(bubbleText?.querySelector("b")).toBeNull();
    expect(bubbleText?.querySelector("strong")).toBeNull();
  });

  it("renders a timestamp only when createdAt is present", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const time = container.querySelector("time");
    expect(time).not.toBeNull();
    expect(time?.getAttribute("dateTime")).toBe(
      new Date(FIXED_CREATED_AT).toISOString(),
    );
    expect(time?.textContent).toBe(
      new Date(FIXED_CREATED_AT).toLocaleTimeString("pt-BR", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    );
  });

  it("renders no time element for a non-finite createdAt", () => {
    const { container } = renderPanel({
      turn: makeTurn({ createdAt: Number.NaN }),
    });
    expect(container.querySelector("time")).toBeNull();
    expect(container.textContent).toContain("Olá");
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
    const link = container.querySelector('[data-slot="message"][aria-label="Agente"] a');
    expect(link?.textContent).toBe("site");
    expect(link?.getAttribute("href")).toBe("https://example.com");
    expect(link?.getAttribute("target")).toBe("_blank");
    expect(link?.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("ACC-119: assistant markdown tables render inside a horizontal-scroll frame; plain text has none", () => {
    const tableText = [
      "| Produto | Preço |",
      "| --- | --- |",
      "| fone | 10 |",
    ].join("\n");
    const tabled = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: tableText,
            clarification: null,
            commits: [],
            blocked: [],
          },
        }),
      }),
    });
    const wrap = tabled.container.querySelector(".markdown-table-wrap");
    expect(wrap).not.toBeNull();
    const table = wrap?.querySelector("table");
    expect(table).not.toBeNull();
    expect(table?.textContent).toContain("fone");
    expect(table?.textContent).toContain("Preço");
    tabled.unmount();

    const plain = renderPanel({
      turn: makeTurn({
        response: makeResponse({
          outcome: {
            text: "sem tabela",
            clarification: null,
            commits: [],
            blocked: [],
          },
        }),
      }),
    });
    expect(plain.container.querySelector(".markdown-table-wrap")).toBeNull();
    expect(
      plain.container.querySelector(".bubble-markdown")?.textContent,
    ).toContain("sem tabela");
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
    const link = container.querySelector('[data-slot="message"][aria-label="Agente"] a');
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

  it("ACC-110: shows the thinking status row only while sending", () => {
    const idle = renderPanel({ sending: false });
    expect(idle.container.textContent).not.toContain("Pensando…");
    idle.unmount();

    const sending = renderPanel({ sending: true });
    expect(sending.container.textContent).toContain("Pensando…");
    expect(sending.container.querySelector(".bubble-thinking")).toBeNull();
    expect(sending.container.querySelector(".thinking-status")).not.toBeNull();
    const status = sending.container.querySelector('[role="status"]');
    expect(status).not.toBeNull();
    expect(status?.getAttribute("aria-label")).toBe("Pensando…");
    // No thinkingStatusText prop: the default copy is the sr-only span.
    expect(
      status?.querySelector(".sr-only")?.textContent,
    ).toBe("Pensando…");
  });

  it("ACC-110: thinkingStatusText renders as the visible status text while sending", () => {
    const { container } = renderPanel({
      sending: true,
      thinkingStatusText: "Buscando produtos…",
    });
    const row = container.querySelector(".thinking-status");
    expect(row).not.toBeNull();
    // Custom text replaces (not accompanies) the sr-only default and
    // is itself visible: exact row text, no sr-only span anywhere.
    expect(row?.textContent).toBe("Buscando produtos…");
    expect(row?.querySelector(".sr-only")).toBeNull();
    expect(row?.getAttribute("role")).toBe("status");
    expect(row?.getAttribute("aria-label")).toBe("Pensando…");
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

  it("ACC-112: shows the destructive error bubble and calls onRetry with the turn id", () => {
    const { container, onRetry } = renderPanel({
      turn: makeTurn({ response: null, failed: true }),
    });
    const errorBubble = container.querySelector(
      '[data-slot="bubble"][data-variant="destructive"]',
    );
    expect(errorBubble).not.toBeNull();
    expect(errorBubble?.getAttribute("data-align")).toBe("start");
    expect(
      errorBubble?.querySelector('[data-slot="bubble-content"]'),
    ).not.toBeNull();
    // Absent failureMessage: exact default copy (precedence baseline).
    expect(container.querySelector(".error-text")?.textContent).toBe(
      "Não foi possível enviar sua mensagem. Tente novamente.",
    );
    const retry = screen.getByRole("button", { name: "Tentar novamente" }) as HTMLButtonElement;
    expect(retry.disabled).toBe(false);
    expect(retry.closest('[data-slot="message-footer"]')).not.toBeNull();
    fireEvent.click(retry);
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onRetry).toHaveBeenCalledWith("turn-1");
  });

  it("ACC-112: retry is disabled while sending (and enabled otherwise)", () => {
    const { onRetry } = renderPanel({
      turn: makeTurn({ response: null, failed: true }),
      sending: true,
    });
    const retry = screen.getByRole("button", { name: "Tentar novamente" }) as HTMLButtonElement;
    expect(retry.disabled).toBe(true);
    fireEvent.click(retry);
    expect(onRetry).not.toHaveBeenCalled();
  });

  it("no error bubble when failed but a response is present", () => {
    const { container } = renderPanel({
      turn: makeTurn({ failed: true }),
    });
    expect(
      container.querySelector('[data-slot="bubble"][data-variant="destructive"]'),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Tentar novamente" }),
    ).toBeNull();
    expect(container.textContent).toContain("Resposta do agente.");
  });

  it("no error bubble for a pending turn (not failed, no response yet)", () => {
    const { container } = renderPanel({
      turn: makeTurn({ response: null, failed: false }),
    });
    expect(
      container.querySelector('[data-slot="bubble"][data-variant="destructive"]'),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Tentar novamente" }),
    ).toBeNull();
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
    expect(
      container.querySelector('[data-slot="bubble"][data-variant="destructive"]'),
    ).not.toBeNull();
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

  it("ACC-114: keeps the transcript content as a polite busy-marked log region", () => {
    // Idle: aria-busy false. A hardcoded-false mutant survives this
    // half alone, so the sending half pins the true state too.
    const idle = renderPanel({ turn: makeTurn(), sending: false });
    const idleContent = idle.container.querySelector(
      '[data-slot="message-scroller-content"]',
    );
    expect(idleContent?.getAttribute("role")).toBe("log");
    expect(idleContent?.getAttribute("aria-live")).toBe("polite");
    expect(idleContent?.getAttribute("aria-relevant")).toBe("additions");
    expect(idleContent?.getAttribute("aria-busy")).toBe("false");
    expect(
      idle.container
        .querySelector('[data-slot="message-scroller"]')
        ?.getAttribute("aria-live"),
    ).toBe("polite");
    idle.unmount();

    const sending = renderPanel({ turn: makeTurn(), sending: true });
    const sendingContent = sending.container.querySelector(
      '[data-slot="message-scroller-content"]',
    );
    expect(sendingContent?.getAttribute("role")).toBe("log");
    expect(sendingContent?.getAttribute("aria-relevant")).toBe("additions");
    expect(sendingContent?.getAttribute("aria-busy")).toBe("true");
  });

  it("ACC-109: assistant outcome is bare content (no Bubble) with avatar and Agente meta", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const assistant = container.querySelector(
      '[data-slot="message"][aria-label="Agente"]',
    );
    expect(assistant).not.toBeNull();
    expect(assistant?.getAttribute("data-align")).toBe("start");
    expect(assistant?.querySelector('[data-slot="bubble"]')).toBeNull();
    expect(assistant?.querySelector(".avatar")?.textContent).toBe("A");
    expect(assistant?.textContent).toContain("Agente");
    expect(assistant?.textContent).toContain("Resposta do agente.");
  });

  it("ACC-111: completion replaces the thinking row with the outcome", () => {
    const pending = makeConversation([makeTurn({ response: null })]);
    const utils = render(
      <ChatPanel
        conversations={[pending]}
        activeConversation={pending}
        sending={true}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(
      utils.container.querySelector(".thinking-status"),
    ).not.toBeNull();
    const completed = makeConversation([makeTurn()]);
    utils.rerender(
      <ChatPanel
        conversations={[completed]}
        activeConversation={completed}
        sending={false}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(utils.container.querySelector(".thinking-status")).toBeNull();
    expect(utils.container.textContent).toContain("Resposta do agente.");
  });

  it("ACC-113: scroller slots render turns and switching conversation swaps them", () => {
    const convA: LocalConversation = {
      ...makeConversation([makeTurn({ userMessage: "primeira conv" })]),
      id: "conv-a",
    };
    const convB: LocalConversation = {
      ...makeConversation([
        makeTurn({ id: "turn-9", userMessage: "segunda conv" }),
      ]),
      id: "conv-b",
    };
    const utils = render(
      <ChatPanel
        conversations={[convA, convB]}
        activeConversation={convA}
        sending={false}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(
      utils.container.querySelector('[data-slot="message-scroller"]'),
    ).not.toBeNull();
    expect(
      utils.container.querySelector(
        '[data-slot="message-scroller-viewport"]',
      )?.getAttribute("aria-label"),
    ).toBe("Mensagens");
    expect(
      utils.container.querySelectorAll('[data-slot="message-scroller-item"]'),
    ).toHaveLength(1);
    expect(utils.container.textContent).toContain("primeira conv");
    utils.rerender(
      <ChatPanel
        conversations={[convA, convB]}
        activeConversation={convB}
        sending={false}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(utils.container.textContent).toContain("segunda conv");
    expect(utils.container.textContent).not.toContain("primeira conv");
  });

  // The primitive stamps scrollAnchor/messageId as data attributes, so
  // a dropped scrollAnchor or messageId on a turn Item is observable
  // in jsdom without any geometry. The thinking row is NOT an anchor.
  it("ACC-113: every turn item is a scroll anchor carrying its turn id; thinking is not", () => {
    const { container } = renderPanel({
      turns: [
        makeTurn({ id: "turn-1" }),
        makeTurn({ id: "turn-2", userMessage: "segunda" }),
      ],
      sending: true,
    });
    const items = container.querySelectorAll(
      '[data-slot="message-scroller-item"]',
    );
    expect(items).toHaveLength(3);
    expect(items[0].getAttribute("data-scroll-anchor")).toBe("true");
    expect(items[0].getAttribute("data-message-id")).toBe("turn-1");
    expect(items[1].getAttribute("data-scroll-anchor")).toBe("true");
    expect(items[1].getAttribute("data-message-id")).toBe("turn-2");
    expect(items[2].getAttribute("data-scroll-anchor")).toBe("false");
    expect(items[2].getAttribute("data-message-id")).toBeNull();
    expect(
      container
        .querySelector('[data-slot="message-scroller-viewport"]')
        ?.className,
    ).toContain("scroll-fade-b");
  });

  it("ACC-113: the empty-state welcome item is not a scroll anchor", () => {
    const { container } = renderPanel();
    const item = container.querySelector(
      '[data-slot="message-scroller-item"]',
    );
    expect(item?.getAttribute("data-scroll-anchor")).toBe("false");
    expect(item?.getAttribute("data-message-id")).toBeNull();
  });

  it("ACC-113: jump-to-end button points end with the authored label", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const button = container.querySelector(
      '[data-slot="message-scroller-button"]',
    );
    expect(button).not.toBeNull();
    expect(button?.getAttribute("data-direction")).toBe("end");
    expect(button?.getAttribute("type")).toBe("button");
    expect(button?.querySelector(".sr-only")?.textContent).toBe(
      "Ir para o fim",
    );
    // Dropping the authored children falls back to the primitive's
    // English default copy.
    expect(button?.textContent).not.toContain("Scroll to end");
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

describe("ChatPanel composer (ACC-116)", () => {
  function composer() {
    return screen.getByLabelText("Mensagem") as HTMLTextAreaElement;
  }
  function sendButton() {
    return screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement;
  }

  it("Enter sends the trimmed draft once and clears it", () => {
    const { onSend } = renderPanel();
    fireEvent.change(composer(), { target: { value: "  olá mundo  " } });
    // Enter is preventDefaulted (no newline insertion / form post).
    expect(fireEvent.keyDown(composer(), { key: "Enter" })).toBe(false);
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledWith("olá mundo");
    expect(composer().value).toBe("");
  });

  it("Shift+Enter inserts a newline instead of sending", () => {
    const { onSend } = renderPanel();
    fireEvent.change(composer(), { target: { value: "linha um" } });
    expect(
      fireEvent.keyDown(composer(), { key: "Enter", shiftKey: true }),
    ).toBe(true);
    expect(onSend).not.toHaveBeenCalled();
    expect(composer().value).toBe("linha um");
  });

  it("non-Enter keys never send", () => {
    const { onSend } = renderPanel();
    fireEvent.change(composer(), { target: { value: "abc" } });
    fireEvent.keyDown(composer(), { key: "x" });
    fireEvent.keyDown(composer(), { key: "Escape" });
    expect(onSend).not.toHaveBeenCalled();
  });

  it("empty and whitespace drafts send nothing and keep Enviar disabled", () => {
    const { onSend } = renderPanel();
    expect(sendButton().disabled).toBe(true);
    fireEvent.keyDown(composer(), { key: "Enter" });
    fireEvent.change(composer(), { target: { value: "   " } });
    expect(sendButton().disabled).toBe(true);
    fireEvent.keyDown(composer(), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
  });

  it("clicking Enviar sends the trimmed draft through the form path", () => {
    const { onSend } = renderPanel();
    fireEvent.change(composer(), { target: { value: "  via botão  " } });
    expect(sendButton().disabled).toBe(false);
    fireEvent.click(sendButton());
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledWith("via botão");
    expect(composer().value).toBe("");
  });

  it("ACC-110/116: while sending the textarea stays enabled, typing is retained, and Enter sends nothing", () => {
    const { onSend } = renderPanel({ sending: true });
    // ACC-110: only the send button is disabled while sending; the
    // textarea stays enabled so the next message can be composed.
    expect(composer().disabled).toBe(false);
    fireEvent.change(composer(), { target: { value: "rascunho enquanto envia" } });
    expect(composer().value).toBe("rascunho enquanto envia");
    expect(sendButton().disabled).toBe(true);
    // ACC-116 append: Enter while the previous message is still
    // sending submits nothing and the typed draft is retained.
    fireEvent.keyDown(composer(), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(composer().value).toBe("rascunho enquanto envia");
  });

  it("while idle the composer textarea is enabled", () => {
    renderPanel({ sending: false });
    expect(composer().disabled).toBe(false);
  });

  it("ACC-116: composer renders through the InputGroup graph with Enviar as the addon submit", () => {
    renderPanel();
    const ta = composer();
    const group = ta.closest('[data-slot="input-group"]');
    expect(group).not.toBeNull();
    // DOM pins for touched props with no other observation point:
    // the group class (flex slot), the vendored control slot (proves
    // InputGroupTextarea, not a plain Textarea/input swap), the
    // retained rows, and the size="sm" the vendored button emits as
    // data-size (its default is xs).
    expect(group?.classList.contains("composer-group")).toBe(true);
    expect(ta.getAttribute("data-slot")).toBe("input-group-control");
    expect(ta.rows).toBe(3);
    const addon = group?.querySelector('[data-slot="input-group-addon"]');
    expect(addon).not.toBeNull();
    expect(addon?.getAttribute("data-align")).toBe("block-end");
    const btn = sendButton();
    expect(btn.type).toBe("submit");
    expect(btn.getAttribute("data-size")).toBe("sm");
    expect(addon?.contains(btn)).toBe(true);
  });

  it("ACC-116: composer textarea keeps the imperative ref (autofocus on mount)", () => {
    renderPanel();
    // ref={inputRef} removal leaves every behavioral test green but
    // kills the mount/sending focus effects and the autosize effect
    // (both drive inputRef.current); activeElement is the observable.
    expect(document.activeElement).toBe(composer());
  });

  it("ACC-116: textarea pins field-sizing-fixed so the imperative 160px autosize owns growth", () => {
    renderPanel();
    // Tailwind-merge (cn) must resolve field-sizing-fixed over the
    // vendored textarea's field-sizing-content, or CSS auto-growth
    // fights the imperative COMPOSER_MAX_HEIGHT_PX cap. jsdom has no
    // layout, so the pin is class-level; geometry truth is the
    // multiline browser screenshots.
    // Token-exact (classList), not substring: "composer-inputx"
    // contains "composer-input" yet carries no styles (probe-proven
    // survivor of toContain).
    expect(composer().classList.contains("field-sizing-fixed")).toBe(true);
    expect(composer().classList.contains("field-sizing-content")).toBe(false);
    expect(composer().classList.contains("composer-input")).toBe(true);
  });

  it("ACC-116: composer field carries no focus outline/ring and send sits right", () => {
    renderPanel();
    const ta = composer();
    // Token-exact classList pins: these focus tokens are added only by
    // OUR composition (the vendored chain carries outline-none and
    // focus-visible:ring-0 but not focus-visible:outline-none), so a
    // dropped className edit or a cn merge that swallows them fails here.
    expect(ta.classList.contains("focus-visible:outline-none")).toBe(true);
    expect(ta.classList.contains("focus-visible:ring-0")).toBe(true);
    const group = ta.closest('[data-slot="input-group"]');
    expect(group?.classList.contains("focus-within:border-ring")).toBe(true);
    // The vendored group carries has-[...]:focus-visible]:ring-[3px];
    // our has-ring-0 must survive the cn merge over it or the focus
    // halo returns in a browser (jsdom cannot paint it either way).
    expect(
      group?.classList.contains(
        "has-[[data-slot=input-group-control]:focus-visible]:ring-0",
      ),
    ).toBe(true);
    const addon = group?.querySelector('[data-slot="input-group-addon"]');
    // cn (tailwind-merge) must resolve our justify-end over the vendored
    // block-end justify-start; a substring pin would pass on either.
    expect(addon?.classList.contains("justify-end")).toBe(true);
    expect(addon?.classList.contains("justify-start")).toBe(false);
    expect(addon?.getAttribute("data-align")).toBe("block-end");
    expect(addon?.contains(sendButton())).toBe(true);
  });
});

describe("ChatPanel send icon and conversation id (draft supplement)", () => {
  const FULL_A = "a1b2c3d4-5678-90ab-cdef-0123456789ab";
  const FULL_B = "b9c8d7e6-1111-2222-3333-444444444444";

  function stubClipboard(value: unknown) {
    Object.defineProperty(navigator, "clipboard", {
      value,
      configurable: true,
    });
  }

  function copyButton() {
    return screen.getByRole("button", {
      name: "Copiar ID da conversa",
    }) as HTMLButtonElement;
  }

  function shortIdSpan() {
    return document.querySelector(".conversation-session-id");
  }

  function expectShortId(full: string) {
    const span = shortIdSpan();
    expect(span?.tagName).toBe("SPAN");
    expect(span?.textContent).toBe(full.slice(0, 8));
    expect(span?.getAttribute("title")).toBe(full);
    expect(copyButton().getAttribute("title")).toBe(full);
  }

  it("T1: send button is an icon-only submit in the block-end addon", () => {
    const { container } = renderPanel();
    const btn = screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement;
    const svg = btn.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg?.getAttribute("aria-hidden")).toBe("true");
    expect(btn.textContent.trim()).toBe("");
    expect(btn.type).toBe("submit");
    expect(btn.getAttribute("data-size")).toBe("sm");
    const addon = btn.closest('[data-slot="input-group-addon"]');
    expect(addon).not.toBeNull();
    expect(addon?.getAttribute("data-align")).toBe("block-end");
    expect(container.querySelector('[data-slot="input-group-addon"]')?.contains(btn)).toBe(true);
  });

  it("T2: enabled send button carries circle and disabled treatment classes", () => {
    renderPanel();
    const ta = screen.getByLabelText("Mensagem") as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: "olá" } });
    const btn = screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement;
    expect(btn.disabled).toBe(false);
    expect(btn.classList.contains("rounded-full")).toBe(true);
    expect(btn.className).toContain("disabled:bg-muted");
    expect(btn.className).toContain("disabled:text-muted-foreground");
    expect(btn.className).toContain("size-8");
    expect(btn.className).toContain("p-0");
  });

  it("T3: null session renders no copy-id button and no session row", () => {
    const { container } = renderPanel({ sessionId: null });
    expect(
      screen.queryByRole("button", { name: "Copiar ID da conversa" }),
    ).toBeNull();
    expect(container.querySelector(".conversation-session")).toBeNull();
    expect(container.querySelector(".conversation-session-id")).toBeNull();
    expect(container.querySelector(".conversation-session-copy")).toBeNull();
  });

  it("T4: present session renders short id span, full titles, exact icon button", () => {
    const { container } = renderPanel({ sessionId: FULL_A });
    const btn = copyButton();
    expectShortId(FULL_A);
    const span = container.querySelector(".conversation-session-id");
    expect(span?.closest("button")).toBeNull();
    expect(span?.nextElementSibling).toBe(btn);
    expect(btn.textContent).toBe("");
    expect(btn.getAttribute("aria-label")).toBe("Copiar ID da conversa");
    expect(btn.getAttribute("type")).toBe("button");
    expect(btn.type).toBe("button");
    expect(btn.classList.contains("conversation-session-copy")).toBe(true);
    const svg = btn.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg?.getAttribute("viewBox")).toBe("0 0 24 24");
    const paths = Array.from(btn.querySelectorAll("path")).map((p) =>
      p.getAttribute("d"),
    );
    expect(paths).toEqual([
      "M8 10a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2Z",
      "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2",
    ]);
    const row = container.querySelector(".conversation-session");
    expect(row).not.toBeNull();
    const label = row?.querySelector("span");
    expect(label?.textContent).toBe("ID da conversa");
    expect(label).not.toBeNull();
    expect(btn.contains(label ?? null)).toBe(false);
    expect(label?.closest("button")).toBeNull();
    expect(row?.contains(btn)).toBe(true);
  });

  it("T5: click copies the full session id once", () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    stubClipboard({ writeText });
    renderPanel({ sessionId: FULL_A });
    fireEvent.click(copyButton());
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(FULL_A);
  });

  it("T6a: undefined clipboard is a silent no-op", () => {
    stubClipboard(undefined);
    const { container } = renderPanel({ sessionId: FULL_A });
    const btn = copyButton();
    expect(() => fireEvent.click(btn)).not.toThrow();
    expectShortId(FULL_A);
    expect(container.querySelector(".conversation-session")).not.toBeNull();
  });

  it("T6b: rejected writeText is swallowed with UI unchanged", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    stubClipboard({ writeText });
    const { container } = renderPanel({ sessionId: FULL_A });
    const btn = copyButton();
    expect(() => fireEvent.click(btn)).not.toThrow();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(FULL_A);
    expectShortId(FULL_A);
    expect(container.querySelector(".conversation-session")).not.toBeNull();
  });

  it("T7: rerender null -> A -> B -> null transitions short/title/absent", () => {
    const renderWith = (sessionId: string | null) => {
      const conversation = makeConversation([], sessionId);
      return (
        <ChatPanel
          conversations={[conversation]}
          activeConversation={conversation}
          sending={false}
          onSelectConversation={vi.fn()}
          onNewConversation={vi.fn()}
          onSend={vi.fn()}
          onRetry={vi.fn()}
        />
      );
    };
    const utils = render(renderWith(null));
    expect(
      screen.queryByRole("button", { name: "Copiar ID da conversa" }),
    ).toBeNull();

    utils.rerender(renderWith(FULL_A));
    expectShortId(FULL_A);

    utils.rerender(renderWith(FULL_B));
    expectShortId(FULL_B);

    utils.rerender(renderWith(null));
    expect(
      screen.queryByRole("button", { name: "Copiar ID da conversa" }),
    ).toBeNull();
    expect(utils.container.querySelector(".conversation-session")).toBeNull();
  });

  it("H1/T8: synchronously throwing writeText is swallowed (try/catch)", async () => {
    const writeText = vi.fn(() => {
      throw new Error("sync denied");
    });
    stubClipboard({ writeText });
    renderPanel({ sessionId: FULL_A });
    const reported: string[] = [];
    const onWindowError = (event: ErrorEvent) => {
      reported.push(event.message);
    };
    window.addEventListener("error", onWindowError);
    try {
      // fireEvent.click alone does not rethrow handler errors in this
      // React/jsdom setup (proven by trial: try/catch removal yields
      // 64 passed plus 1 vitest unhandled error), so also capture
      // window error reports, scoped to this click.
      expect(() => fireEvent.click(copyButton())).not.toThrow();
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(reported).toEqual([]);
    } finally {
      window.removeEventListener("error", onWindowError);
    }
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(FULL_A);
    expectShortId(FULL_A);
  });

  it("H2/T9: send and scroll-down svg path data are the exact arrow glyphs", () => {
    const { container } = renderPanel({ turn: makeTurn() });
    const sendBtn = screen.getByRole("button", { name: "Enviar" });
    // Exact ordered path equality (stronger than contains): kills glyph
    // swaps (up<->down), single-path deletion/duplication, and order
    // swaps in the shared AuthoredIconShell.
    const sendPaths = Array.from(sendBtn.querySelectorAll("path")).map(
      (p) => p.getAttribute("d"),
    );
    expect(sendPaths).toEqual(["M12 19V5", "m5 12 7-7 7 7"]);
    const sendSvg = sendBtn.querySelector("svg");
    expect(sendSvg?.getAttribute("viewBox")).toBe("0 0 24 24");
    expect(sendSvg?.getAttribute("stroke")).toBe("currentColor");
    expect(sendSvg?.getAttribute("fill")).toBe("none");
    expect(sendSvg?.getAttribute("stroke-width")).toBe("2");
    const scrollBtn = container.querySelector(
      '[data-slot="message-scroller-button"]',
    );
    const scrollPaths = Array.from(
      scrollBtn?.querySelectorAll("path") ?? [],
    ).map((p) => p.getAttribute("d"));
    expect(scrollPaths).toEqual(["M12 5v14", "m19 12-7 7-7-7"]);
  });

  it("H3/T10: send button emits data-variant default and exact Enviar label", () => {
    renderPanel();
    const btn = screen.getByRole("button", {
      name: "Enviar",
    }) as HTMLButtonElement;
    // InputGroupButton defaults variant to ghost and forwards it to
    // Button, which stamps data-variant. Only the explicit
    // variant="default" in ChatPanel emits "default"; the class pins
    // in T2 cannot see a default->ghost swap.
    expect(btn.getAttribute("data-variant")).toBe("default");
    expect(btn.getAttribute("aria-label")).toBe("Enviar");
  });

  it("H4/T11: empty-string sessionId renders no copy-id row", () => {
    const { container } = renderPanel({ sessionId: "" });
    expect(
      screen.queryByRole("button", { name: "Copiar ID da conversa" }),
    ).toBeNull();
    expect(container.querySelector(".conversation-session")).toBeNull();
    expect(container.querySelector(".conversation-session-id")).toBeNull();
    expect(container.querySelector(".conversation-session-copy")).toBeNull();
  });

  it("H5/T12: rejected writeText is handled on the returned promise, UI unchanged", async () => {
    // A floating rejection is invisible in this jsdom setup: proven by
    // trial that T6b passes with .catch removed. Two masking layers:
    // vitest's spy (tinyspy) attaches its own rejection handler to
    // mock return values, and jsdom-realm rejections reach neither
    // process nor window unhandledRejection listeners here. So use a
    // plain recorder (no spy) and observe handling directly on the
    // exact promise writeText returns: production must attach a
    // rejection handler (.catch, or .then with a rejection callback)
    // before the rejection can be swallowed.
    let rejectWrite!: (reason: unknown) => void;
    const base = new Promise<void>((_resolve, reject) => {
      rejectWrite = reject;
    });
    let rejectionHandlerAttached = false;
    const originalCatch = base.catch.bind(base);
    const originalThen = base.then.bind(base);
    base.catch = ((onRejected?: (reason: unknown) => void) => {
      rejectionHandlerAttached = true;
      return originalCatch(onRejected);
    }) as typeof base.catch;
    base.then = ((onFulfilled?: unknown, onRejected?: unknown) => {
      if (typeof onRejected === "function") {
        rejectionHandlerAttached = true;
      }
      return originalThen(onFulfilled as never, onRejected as never);
    }) as typeof base.then;
    const calls: string[] = [];
    const writeText = (text: string) => {
      calls.push(text);
      return base;
    };
    stubClipboard({ writeText });
    renderPanel({ sessionId: FULL_A });
    fireEvent.click(copyButton());
    expect(calls).toEqual([FULL_A]);
    expect(rejectionHandlerAttached).toBe(true);
    rejectWrite(new Error("denied"));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(calls).toEqual([FULL_A]);
    expectShortId(FULL_A);
  });

  it("H6/T13: id row and copy follow the active conversation, not the first or a stale render", () => {
    const first: LocalConversation = {
      ...makeConversation([], FULL_B),
      id: "conv-first",
    };
    const second: LocalConversation = {
      ...makeConversation([], FULL_A),
      id: "conv-second",
    };
    const writeText = vi.fn().mockResolvedValue(undefined);
    stubClipboard({ writeText });
    const renderWithActive = (activeConversation: LocalConversation) => (
      <ChatPanel
        conversations={[first, second]}
        activeConversation={activeConversation}
        sending={false}
        onSelectConversation={vi.fn()}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
      />
    );
    const utils = render(renderWithActive(second));
    expectShortId(FULL_A);
    fireEvent.click(copyButton());
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(FULL_A);

    utils.rerender(renderWithActive(first));
    expectShortId(FULL_B);
    fireEvent.click(copyButton());
    expect(writeText).toHaveBeenCalledTimes(2);
    expect(writeText).toHaveBeenLastCalledWith(FULL_B);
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

describe("ChatPanel conversation star (Plan 80 §B.7.8)", () => {
  function renderStar(
    conversation: LocalConversation,
    handlers: { onToggleStar?: (id: string) => void; onSelect?: (id: string) => void } = {},
  ) {
    const onToggleStar = handlers.onToggleStar ?? vi.fn();
    const onSelectConversation = handlers.onSelect ?? vi.fn();
    const utils = render(
      <ChatPanel
        conversations={[conversation]}
        activeConversation={conversation}
        sending={false}
        onSelectConversation={onSelectConversation}
        onNewConversation={vi.fn()}
        onSend={vi.fn()}
        onRetry={vi.fn()}
        onToggleStar={onToggleStar}
      />,
    );
    return { ...utils, onToggleStar, onSelectConversation };
  }

  it("renders off state: aria-pressed false with Favoritar label/title", () => {
    const conv: LocalConversation = {
      ...makeConversation([], "sess-1"),
      starred: false,
    };
    renderStar(conv);
    const star = screen.getByRole("button", {
      name: "Favoritar conversa",
    }) as HTMLButtonElement;
    expect(star.getAttribute("aria-pressed")).toBe("false");
    expect(star.getAttribute("title")).toBe("Favoritar conversa");
    expect(star.getAttribute("type")).toBe("button");
    expect(star.classList.contains("conversation-star")).toBe(true);
    expect(star.disabled).toBe(false);
    expect(star.querySelector("svg")?.getAttribute("fill")).toBe("none");
  });

  it("renders on state: aria-pressed true with Desfavoritar label/title and filled star", () => {
    const conv: LocalConversation = {
      ...makeConversation([], "sess-1"),
      starred: true,
    };
    renderStar(conv);
    const star = screen.getByRole("button", {
      name: "Desfavoritar conversa",
    }) as HTMLButtonElement;
    expect(star.getAttribute("aria-pressed")).toBe("true");
    expect(star.getAttribute("title")).toBe("Desfavoritar conversa");
    expect(star.disabled).toBe(false);
    expect(star.querySelector("svg")?.getAttribute("fill")).toBe(
      "currentColor",
    );
  });

  it("placeholder (sessionId null) renders the star disabled", () => {
    const conv: LocalConversation = {
      ...makeConversation([], null),
      starred: false,
    };
    renderStar(conv);
    const star = screen.getByRole("button", {
      name: "Favoritar conversa",
    }) as HTMLButtonElement;
    expect(star.disabled).toBe(true);
    expect(star.getAttribute("aria-pressed")).toBe("false");
  });

  it("clicking the star calls onToggleStar with the conversation id and does not select", () => {
    const conv: LocalConversation = {
      ...makeConversation([], "sess-1"),
      starred: false,
    };
    const { onToggleStar, onSelectConversation } = renderStar(conv);
    const star = screen.getByRole("button", { name: "Favoritar conversa" });
    // Sibling, never nested inside the conversation-item button.
    expect(star.closest(".conversation-item")).toBeNull();
    fireEvent.click(star);
    expect(onToggleStar).toHaveBeenCalledTimes(1);
    expect(onToggleStar).toHaveBeenCalledWith("conv-1");
    expect(onSelectConversation).not.toHaveBeenCalled();
  });
});
