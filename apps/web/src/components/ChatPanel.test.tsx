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
  thinkingStatusText?: string;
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

  it("while sending the composer is disabled and Enter sends nothing", () => {
    const { onSend } = renderPanel({ sending: true });
    expect(composer().disabled).toBe(true);
    fireEvent.change(composer(), { target: { value: "não enviar" } });
    expect(sendButton().disabled).toBe(true);
    fireEvent.keyDown(composer(), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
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
