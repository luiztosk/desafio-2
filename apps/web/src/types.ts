// Contract types mirroring Plan 30 §1 exactly (landed buyer-api main.py,
// turn_runner.py, schemas.py). Identifiers and comments stay English.

export type TurnStatus = "completed" | "clarification" | "cancelled";

/** Runtime membership set for TurnStatus (unknown statuses fall back). */
export const TURN_STATUSES: ReadonlySet<string> = new Set([
  "completed",
  "clarification",
  "cancelled",
]);

export type ShippingMethod = "pickup" | "standard" | "express";

/** POST /chat request body. Omit session_id (or send null) to create a session. */
export interface ChatRequest {
  message: string;
  session_id?: string | null;
}

/** One OrderCommit entry, rendered verbatim (no prices exist server-side). */
export interface OrderCommitView {
  store: string;
  product_id: string;
  coupon_code: string | null;
}

/**
 * One blocked entry. Server shape is list[dict]; known keys are typed here,
 * unknown keys are tolerated via the index signature and never acted on.
 */
export interface BlockedEntry {
  blocked?: unknown;
  tool?: unknown;
  required?: unknown;
  remaining?: unknown;
  [key: string]: unknown;
}

export interface TurnOutcomeView {
  text: string | null;
  clarification: string | null;
  commits: OrderCommitView[];
  blocked: BlockedEntry[];
}

export interface ChatResponse {
  task_id: string;
  session_id: string;
  status: TurnStatus;
  outcome: TurnOutcomeView;
}

/** POST /chat/tasks 202 body (Plan 63 §20 pin 2). */
export interface ChatTaskCreated {
  task_id: string;
  session_id: string;
  status: "queued";
}

/** Non-terminal poll body: task_status only, no outcome leak. */
export interface ChatTaskPollQueued {
  task_id: string;
  session_id: string;
  task_status: "queued";
}

export interface ChatTaskPollRunning {
  task_id: string;
  session_id: string;
  task_status: "running";
}

/** Completed poll body: sync ChatResponse fields plus task_status. */
export interface ChatTaskPollCompleted extends ChatResponse {
  task_status: "completed";
}

export interface ChatTaskPollFailed {
  task_id: string;
  session_id: string;
  status: "failed";
  task_status: "failed";
  outcome: TurnOutcomeView;
  spend_total_usdc: number;
}

/** GET /chat/tasks/{id} body, discriminated by task_status. */
export type ChatTaskPollBody =
  | ChatTaskPollQueued
  | ChatTaskPollRunning
  | ChatTaskPollCompleted
  | ChatTaskPollFailed;

/** PUT /settings response: always all four fields, fully merged. */
export interface SettingsPayload {
  postal_code: string | null;
  shipping_method: ShippingMethod | null;
  customer_profile: Record<string, unknown>;
  per_turn_spending_usdc: number;
  disabled_tools: string[];
}

/**
 * PUT /settings request body: fields present replace the stored value
 * (explicit null clears postal_code/shipping_method), absent fields keep it.
 * per_turn_spending_usdc must be a real JSON number >= 0, never a string.
 */
export interface SettingsPatch {
  postal_code?: string | null;
  shipping_method?: ShippingMethod | null;
  customer_profile?: Record<string, unknown>;
  per_turn_spending_usdc?: number;
  disabled_tools?: string[];
}

/** One GET /tools entry (Plan 80 §B.7.4): catalog order, verbatim id. */
export interface ToolInfo {
  id: string;
  kind: "free" | "paid";
  price_usdc: number | null;
  enabled: boolean;
}

/** POST /admin/invites request body (Plan 55 §D5.1). */
export interface InviteRequest {
  email: string;
  admin: boolean;
}

/** POST /admin/invites response body (Plan 55 §D5.1). */
export interface InviteResponse {
  status: string;
  email: string;
  admin: boolean;
}

/** One bounded per-call tool entry on a TRACE record (Plan 80 BE-1). */
export interface ToolCallView {
  seq: number;
  tool: string;
  kind: string;
  outcome: string;
  spend_usdc: number;
  params?: Record<string, unknown>;
  result?: string | null;
}

/** One trace record from GET /admin/traces (Plan 64 §D3, Plan 59 §D-C). */
export interface TraceRecordView {
  task_id: string;
  user_id: string;
  /** Absent on pre-session-filter records (legacy tolerance). */
  session_id?: string;
  created_at: string;
  status: string;
  cap_usdc: number;
  spend_total_usdc: number;
  commits: OrderCommitView[];
  blocked: BlockedEntry[];
  /** Absent on pre-enrichment records (Plan 80 ACC-121 tolerance). */
  tool_calls?: ToolCallView[];
}

/** GET /admin/traces query (Plan 64 §D3). */
export interface AdminTracesQuery {
  user_id: string;
  limit: number;
}

/** GET /admin/traces response body (Plan 64 §D3). */
export interface AdminTracesResponse {
  traces: TraceRecordView[];
  count: number;
  limit: number;
  user_id: string | null;
}

/** One session summary from GET /sessions (Plan 69 §D-A). */
export interface SessionSummaryView {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  starred?: boolean;
}

/** GET /sessions response body (Plan 69 §D-A). */
export interface SessionsResponse {
  sessions: SessionSummaryView[];
  count: number;
  limit: number;
}

/**
 * One stored history entry from GET /sessions/{id} (Plan 69 §D-A/§D-C).
 * All fields beyond role are optional: pre-enrichment entries carry no
 * task_id/commits/blocked and must restore with defaults.
 */
export interface HistoryEntryView {
  role: string;
  content?: string | null;
  status?: string | null;
  clarification?: string | null;
  task_id?: string | null;
  commits?: OrderCommitView[];
  blocked?: BlockedEntry[];
}

/** GET /sessions/{session_id} response body (Plan 69 §D-A). */
export interface SessionDetailView {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  agent_state: Record<string, unknown>;
  history: HistoryEntryView[];
}

/**
 * Worker WS progress frame (Plan 67 §14.1 wire contract, S5c): one
 * JSON object per tool-lifecycle boundary. `message` is fixed pt-BR
 * copy (§14.2) rendered verbatim in the thinking bubble; `tool` is
 * machine telemetry only and is never rendered. Frames never carry
 * the terminal outcome — poll stays the only outcome truth (Q12).
 */
export type WsProgressPhase = "start" | "done" | "blocked";

export interface WsProgressFrame {
  type: "progress";
  seq: number;
  task_id: string;
  tool: string;
  phase: WsProgressPhase;
  message: string;
  ts: string;
}
