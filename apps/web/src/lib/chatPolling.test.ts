// Plan 63 §20 pins 3/4/6/10: the production poll loop driven with
// vitest fake timers — backoff 1000 -> 2000 -> 5000 capped, token
// resolved before every GET, transient errors keep polling, terminal
// results win at the 600000ms cap, and cancel leaves no timers behind.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../apiClient";
import type { ChatTaskPollCompleted, ChatTaskPollFailed } from "../types";
import { pollChatTask } from "./chatPolling";

const COMPLETED: ChatTaskPollCompleted = {
  task_id: "task-1",
  session_id: "sess-1",
  status: "completed",
  outcome: { text: "pronto", clarification: null, commits: [], blocked: [] },
  task_status: "completed",
};

const PICKED_COMPLETED = {
  task_id: "task-1",
  session_id: "sess-1",
  status: "completed",
  outcome: { text: "pronto", clarification: null, commits: [], blocked: [] },
} as const;

const FAILED: ChatTaskPollFailed = {
  task_id: "task-1",
  session_id: "sess-1",
  status: "failed",
  task_status: "failed",
  outcome: { text: null, clarification: null, commits: [], blocked: [] },
  spend_total_usdc: 0.01,
};

const RUNNING = {
  task_id: "task-1",
  session_id: "sess-1",
  task_status: "running",
} as const;

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

function setup(getImpl: () => Promise<unknown>) {
  const resolveToken = vi.fn().mockResolvedValue("tok-123");
  const getChatTask = vi.fn(getImpl);
  const handle = pollChatTask({
    taskId: "task-1",
    resolveToken,
    getChatTask: getChatTask as never,
  });
  return { handle, resolveToken, getChatTask };
}

describe("pollChatTask backoff (§20 pin 3)", () => {
  it("polls after 1000ms, then 2000ms, then 5000ms capped", async () => {
    const { handle, getChatTask } = setup(async () => RUNNING);

    await vi.advanceTimersByTimeAsync(999);
    expect(getChatTask).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(getChatTask).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(1999);
    expect(getChatTask).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(getChatTask).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(4999);
    expect(getChatTask).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(getChatTask).toHaveBeenCalledTimes(3);

    // Capped: the next delay is 5000 again, not larger.
    await vi.advanceTimersByTimeAsync(4999);
    expect(getChatTask).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(getChatTask).toHaveBeenCalledTimes(4);

    handle.cancel();
    await expect(handle.promise).resolves.toEqual({ kind: "cancelled" });
  });

  it("resolves the token before every GET", async () => {
    const { handle, resolveToken, getChatTask } = setup(async () => RUNNING);
    await vi.advanceTimersByTimeAsync(3000);
    expect(getChatTask).toHaveBeenCalledTimes(2);
    expect(resolveToken).toHaveBeenCalledTimes(2);
    expect(getChatTask).toHaveBeenCalledWith("tok-123", "task-1");
    handle.cancel();
    await handle.promise;
  });
});

describe("pollChatTask terminal classification (§20 pins 3/5)", () => {
  it("queued -> running -> completed resolves completed", async () => {
    const bodies = [
      { task_id: "task-1", session_id: "sess-1", task_status: "queued" as const },
      RUNNING,
      COMPLETED,
    ];
    let index = 0;
    const { handle } = setup(async () => bodies[Math.min(index++, bodies.length - 1)]);
    await vi.advanceTimersByTimeAsync(1000 + 2000 + 5000);
    await expect(handle.promise).resolves.toEqual({
      kind: "completed",
      body: PICKED_COMPLETED,
    });
  });

  it("task_status failed resolves failed", async () => {
    const { handle } = setup(async () => FAILED);
    await vi.advanceTimersByTimeAsync(1000);
    await expect(handle.promise).resolves.toEqual({
      kind: "failed",
      body: FAILED,
    });
  });

  it.each([
    ["clarification", "clarification"],
    ["cancelled", "cancelled"],
    ["weird", "completed"],
  ] as const)("preserves picked status %s as %s", async (wireStatus, expectedStatus) => {
    const body: ChatTaskPollCompleted = {
      ...COMPLETED,
      status: wireStatus as never,
    };
    const { handle } = setup(async () => body);
    await vi.advanceTimersByTimeAsync(1000);
    await expect(handle.promise).resolves.toEqual({
      kind: "completed",
      body: {
        task_id: "task-1",
        session_id: "sess-1",
        status: expectedStatus,
        outcome: COMPLETED.outcome,
      },
    });
  });

  it.each([
    [401, "expired"],
    [404, "not-found"],
    [403, "other-error"],
  ] as const)("ApiError(%s) resolves %s", async (status, kind) => {
    const { handle } = setup(async () => {
      throw new ApiError(status);
    });
    await vi.advanceTimersByTimeAsync(1000);
    const result = await handle.promise;
    expect(result.kind).toBe(kind);
  });

  it.each([0, 500] as const)(
    "transient ApiError(%s) keeps polling until completed",
    async (status) => {
      let calls = 0;
      const { handle, getChatTask } = setup(async () => {
        calls += 1;
        if (calls === 1) {
          throw new ApiError(status);
        }
        return COMPLETED;
      });
      await vi.advanceTimersByTimeAsync(1000);
      await vi.advanceTimersByTimeAsync(2000);
      await expect(handle.promise).resolves.toEqual({
        kind: "completed",
        body: PICKED_COMPLETED,
      });
      expect(getChatTask).toHaveBeenCalledTimes(2);
    },
  );
});

describe("pollChatTask cap and cancel (§20 pins 3/6)", () => {
  it("a non-terminal poll settling at/after 600000ms resolves capped", async () => {
    const { handle, getChatTask } = setup(async () => RUNNING);
    await vi.advanceTimersByTimeAsync(610000);
    await expect(handle.promise).resolves.toEqual({ kind: "capped" });
    const callsAtCap = getChatTask.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60000);
    expect(getChatTask).toHaveBeenCalledTimes(callsAtCap);
  });

  it("a non-terminal poll settling at elapsed 599999ms continues to the next poll", async () => {
    const startedAt = Date.now();
    let calls = 0;
    let settledKind: string | null = null;
    const { handle, getChatTask } = setup(async () => {
      calls += 1;
      if (calls === 1) {
        vi.setSystemTime(startedAt + 599999);
        return RUNNING;
      }
      return COMPLETED;
    });
    void handle.promise.then((result) => {
      settledKind = result.kind;
    });

    await vi.advanceTimersByTimeAsync(1000);
    expect(getChatTask).toHaveBeenCalledTimes(1);
    expect(settledKind).toBeNull();

    await vi.advanceTimersByTimeAsync(2000);
    expect(getChatTask).toHaveBeenCalledTimes(2);
    await expect(handle.promise).resolves.toEqual({
      kind: "completed",
      body: PICKED_COMPLETED,
    });
  });

  it("a non-terminal poll settling at elapsed exactly 600000ms resolves capped", async () => {
    const startedAt = Date.now();
    const { handle, getChatTask } = setup(async () => {
      vi.setSystemTime(startedAt + 600000);
      return RUNNING;
    });
    let settled: { kind: string } | null = null;
    void handle.promise.then((result) => {
      settled = result;
    });

    await vi.advanceTimersByTimeAsync(1000);
    expect(settled).toEqual({ kind: "capped" });
    expect(vi.getTimerCount()).toBe(0);
    const callsAtCap = getChatTask.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60000);
    expect(getChatTask).toHaveBeenCalledTimes(callsAtCap);
  });

  it("a terminal result at/after the cap still wins over capped", async () => {
    const startedAt = Date.now();
    const { handle } = setup(async () =>
      Date.now() - startedAt >= 600000 ? COMPLETED : RUNNING,
    );
    await vi.advanceTimersByTimeAsync(610000);
    await expect(handle.promise).resolves.toEqual({
      kind: "completed",
      body: PICKED_COMPLETED,
    });
  });

  it("cancel before the first poll leaves no timer and makes no GET", async () => {
    const { handle, getChatTask } = setup(async () => COMPLETED);
    handle.cancel();
    await expect(handle.promise).resolves.toEqual({ kind: "cancelled" });
    await vi.advanceTimersByTimeAsync(60000);
    expect(getChatTask).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("cancel while waiting for the next tick stops further polls", async () => {
    const { handle, getChatTask } = setup(async () => RUNNING);
    await vi.advanceTimersByTimeAsync(1000);
    expect(getChatTask).toHaveBeenCalledTimes(1);
    handle.cancel();
    await expect(handle.promise).resolves.toEqual({ kind: "cancelled" });
    await vi.advanceTimersByTimeAsync(60000);
    expect(getChatTask).toHaveBeenCalledTimes(1);
  });
});
