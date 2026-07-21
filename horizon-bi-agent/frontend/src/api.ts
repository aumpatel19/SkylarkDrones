/* Single backend client. Wraps fetch with a JSON body, a 65s timeout (Render
   free-tier cold starts can take ~30s), and maps the backend error contract
   { error: { code, message } } to friendly strings. */

const BASE = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
const TIMEOUT_MS = 65_000;

export type Role = "user" | "assistant";

export interface ChatMessage {
  role: Role;
  content: string;
}

export interface ChatMeta {
  tools_used: string[];
  data_as_of: string | null;
}

export interface ChatResult {
  reply: string;
  meta: ChatMeta;
}

export interface BoardStatus {
  name: string;
  items: number;
  last_fetched: string | null;
}

export interface StatusResult {
  monday_connected: boolean;
  boards: BoardStatus[];
  quality_summary: { total_issues: number };
}

export interface LeadershipResult {
  markdown: string;
  generated_at: string;
}

const FRIENDLY: Record<string, string> = {
  MONDAY_AUTH: "We couldn't authenticate with monday.com. Please check the API token.",
  MONDAY_DOWN: "monday.com is unreachable right now. Please try again shortly.",
  LLM_ERROR: "The assistant is temporarily unavailable. Please try again in a moment.",
  TIMEOUT: "That request took too long. Please retry with a simpler question.",
  BAD_REQUEST: "That request looked malformed. Please try again.",
  INTERNAL: "Something went wrong on our side. Please try again in a moment.",
};

export class ApiError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${BASE}${path}`, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers ?? {}) },
      signal: controller.signal,
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const code = data?.error?.code ?? "INTERNAL";
      const message = FRIENDLY[code] ?? data?.error?.message ?? "Request failed.";
      throw new ApiError(code, message);
    }
    return data as T;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("TIMEOUT", FRIENDLY.TIMEOUT);
    }
    throw new ApiError("MONDAY_DOWN", "Couldn't reach the server. Check your connection and retry.");
  } finally {
    clearTimeout(timer);
  }
}

export function sendChat(messages: ChatMessage[]): Promise<ChatResult> {
  return request<ChatResult>("/api/chat", {
    method: "POST",
    body: JSON.stringify({ messages }),
  });
}

export function getStatus(): Promise<StatusResult> {
  return request<StatusResult>("/api/status", { method: "GET" });
}

export function getLeadershipUpdate(): Promise<LeadershipResult> {
  return request<LeadershipResult>("/api/leadership-update", { method: "POST" });
}
