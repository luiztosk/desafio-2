// Async chat task polling (Plan 63 §20 pins 3/5/6): a setTimeout
// chain that waits for each poll to settle before scheduling the
// next. Delays run 1000ms, 2000ms, then 5000ms capped. The token is
// resolved before every GET. A non-terminal poll settling at/after
// the 600000ms cap ends as capped; a terminal result at/after the
// cap still wins. Cancellation clears the pending timeout and is
// checked after every await, so no timer or poll leaks.

import { ApiError } from "../apiClient";
import type {
  ChatResponse,
  ChatTaskPollBody,
  ChatTaskPollCompleted,
  ChatTaskPollFailed,
  TurnStatus,
} from "../types";
import { TURN_STATUSES } from "../types";

export type ChatPollResult =
  | { kind: "completed"; body: ChatResponse }
  | { kind: "failed"; body: ChatTaskPollFailed }
  | { kind: "expired" }
  | { kind: "not-found" }
  | { kind: "other-error"; error: ApiError }
  | { kind: "capped" }
  | { kind: "cancelled" };

export interface ChatPollHandle {
  promise: Promise<ChatPollResult>;
  cancel: () => void;
}

export interface PollChatTaskOptions {
  taskId: string;
  resolveToken: () => Promise<string>;
  getChatTask: (token: string, taskId: string) => Promise<ChatTaskPollBody>;
}

const FIRST_DELAY_MS = 1000;
const SECOND_DELAY_MS = 2000;
const CAPPED_DELAY_MS = 5000;
const MAX_ELAPSED_MS = 600000;

function delayForStep(step: number): number {
  if (step === 0) {
    return FIRST_DELAY_MS;
  }
  if (step === 1) {
    return SECOND_DELAY_MS;
  }
  return CAPPED_DELAY_MS;
}

function pickCompletedBody(body: ChatTaskPollCompleted): ChatResponse {
  const status: TurnStatus = TURN_STATUSES.has(body.status)
    ? body.status
    : "completed";
  return {
    task_id: body.task_id,
    session_id: body.session_id,
    status,
    outcome: body.outcome,
  };
}

export function pollChatTask(options: PollChatTaskOptions): ChatPollHandle {
  let cancelled = false;
  let settled = false;
  let waiting = false;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let step = 0;
  const startedAt = Date.now();

  let resolvePromise!: (result: ChatPollResult) => void;
  const promise = new Promise<ChatPollResult>((resolve) => {
    resolvePromise = resolve;
  });

  const finish = (result: ChatPollResult) => {
    if (settled) {
      return;
    }
    settled = true;
    waiting = false;
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    resolvePromise(result);
  };

  const scheduleNext = () => {
    if (settled) {
      return;
    }
    if (cancelled) {
      finish({ kind: "cancelled" });
      return;
    }
    const delay = delayForStep(step);
    step += 1;
    waiting = true;
    timer = setTimeout(() => {
      waiting = false;
      timer = null;
      void tick();
    }, delay);
  };

  const tick = async () => {
    if (settled) {
      return;
    }
    if (cancelled) {
      finish({ kind: "cancelled" });
      return;
    }
    let body: ChatTaskPollBody;
    try {
      const token = await options.resolveToken();
      if (cancelled) {
        finish({ kind: "cancelled" });
        return;
      }
      body = await options.getChatTask(token, options.taskId);
    } catch (caught) {
      if (cancelled) {
        finish({ kind: "cancelled" });
        return;
      }
      if (caught instanceof ApiError) {
        if (caught.status === 401) {
          finish({ kind: "expired" });
          return;
        }
        if (caught.status === 404) {
          finish({ kind: "not-found" });
          return;
        }
        if (caught.status === 0 || caught.status === 500) {
          // Transient transport/store fault: keep polling next tick,
          // subject to the same elapsed cap as a non-terminal body.
          if (Date.now() - startedAt >= MAX_ELAPSED_MS) {
            finish({ kind: "capped" });
            return;
          }
          scheduleNext();
          return;
        }
        finish({ kind: "other-error", error: caught });
        return;
      }
      // getChatTask only throws ApiError in production; any other
      // rejection is treated as transient until the cap.
      if (Date.now() - startedAt >= MAX_ELAPSED_MS) {
        finish({ kind: "capped" });
        return;
      }
      scheduleNext();
      return;
    }
    if (cancelled) {
      finish({ kind: "cancelled" });
      return;
    }
    if (body.task_status === "completed") {
      finish({ kind: "completed", body: pickCompletedBody(body) });
      return;
    }
    if (body.task_status === "failed") {
      finish({ kind: "failed", body });
      return;
    }
    if (Date.now() - startedAt >= MAX_ELAPSED_MS) {
      finish({ kind: "capped" });
      return;
    }
    scheduleNext();
  };

  scheduleNext();

  return {
    promise,
    cancel: () => {
      if (settled) {
        return;
      }
      cancelled = true;
      if (waiting) {
        finish({ kind: "cancelled" });
      }
      // In-flight case: tick checks the flag after every await and
      // finishes cancelled once the current await settles.
    },
  };
}
