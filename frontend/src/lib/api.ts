import type { TokenOut } from "./types";

/**
 * API client. The access token lives in memory only; the refresh token is an httpOnly
 * cookie the browser sends to /api/v1/auth, which JavaScript can't read.
 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly fields: Record<string, string> = {},
  ) {
    super(message);
  }
}

let accessToken: string | null = null;
let refreshing: Promise<TokenOut | null> | null = null;
const listeners = new Set<(session: TokenOut | null) => void>();

export function setSession(session: TokenOut | null) {
  accessToken = session?.access_token ?? null;
  for (const listener of listeners) listener(session);
}

export function onSession(listener: (session: TokenOut | null) => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const WEB = { "X-Requested-With": "paystream-web" };

function postRefresh(): Promise<Response> {
  return fetch("/api/v1/auth/refresh", {
    method: "POST",
    credentials: "same-origin",
    headers: WEB,
  });
}

/**
 * Trades the refresh cookie for a new access token. A refresh token works once, and the
 * server treats a second use as theft and signs the user out everywhere. So callers in
 * this tab share one request, and tabs take turns through a browser-wide lock: by the
 * time the next tab's turn comes, the cookie it sends is the new one.
 */
export function refreshSession(): Promise<TokenOut | null> {
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
  const request: Promise<Response> = locks
    ? // resolves with the callback's result once its promise settles
      (locks.request("paystream-refresh", () => postRefresh()) as unknown as Promise<Response>)
    : postRefresh();
  refreshing ??= request
    .then(async (r) => (r.ok ? ((await r.json()) as TokenOut) : null))
    .catch(() => null)
    .then((session) => {
      if (!session) document.cookie = "ps_has_session=; Max-Age=0; Path=/; SameSite=Strict";
      setSession(session);
      return session;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

function fieldName(loc: unknown[]): string {
  return String(loc.filter((p) => p !== "body" && p !== "query" && p !== "header").join("."));
}

async function toError(response: Response): Promise<ApiError> {
  let detail: unknown;
  try {
    detail = (await response.json()).detail;
  } catch {
    detail = undefined;
  }
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: ["body", "amount_cents"], msg: "..."}]
    const fields: Record<string, string> = {};
    for (const item of detail as { loc: unknown[]; msg: string }[]) {
      // Pydantic prefixes some messages; people only need the reason.
      fields[fieldName(item.loc)] = item.msg.replace(/^(Value error, |value is not a valid email address: )/, "");
    }
    const first = Object.entries(fields)[0];
    return new ApiError(response.status, first ? `${first[0]}: ${first[1]}` : "Check the form.", fields);
  }
  if (typeof detail === "string") return new ApiError(response.status, detail);
  if (response.status >= 500) {
    return new ApiError(response.status, "PayStream hit a problem on its side. Try again in a moment.");
  }
  return new ApiError(response.status, `Request failed (${response.status}).`);
}

interface Options {
  method?: string;
  body?: unknown;
  idempotencyKey?: string;
  signal?: AbortSignal;
}

/**
 * A random id for this browser, kept in local storage. The server stores only a keyed
 * hash of it, to tell a payment from a device used before from one from a new device.
 */
function deviceId(): string | null {
  try {
    let id = localStorage.getItem("ps_device");
    if (!id) {
      id = crypto.randomUUID();
      localStorage.setItem("ps_device", id);
    }
    return id;
  } catch {
    return null; // storage blocked: the server falls back to the browser and network
  }
}

async function send(path: string, opts: Options): Promise<Response> {
  const headers: Record<string, string> = { ...WEB };
  const device = deviceId();
  if (device) headers["X-Device-Id"] = device;
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  try {
    return await fetch(path, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      credentials: "same-origin",
      signal: opts.signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "Can't reach PayStream. Check your connection and try again.");
  }
}

/** Calls the API; on an expired access token, refreshes once and retries. */
export async function request(path: string, opts: Options = {}): Promise<Response> {
  let response = await send(path, opts);
  if (response.status === 401 && accessToken && !path.startsWith("/api/v1/auth/")) {
    const session = await refreshSession();
    if (session) response = await send(path, opts);
  }
  if (!response.ok) throw await toError(response);
  return response;
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const response = await request(path, opts);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

/**
 * Posts and reads a Server-Sent Events reply, one JSON object per `data:` line, calling
 * onEvent for each as it arrives.
 */
export async function stream<T>(path: string, body: unknown, onEvent: (event: T) => void, signal?: AbortSignal): Promise<void> {
  const response = await request(path, { method: "POST", body, signal });
  if (!response.body) throw new ApiError(0, "This browser can't read streamed replies.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end = buffer.indexOf("\n\n");
    while (end >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      for (const line of block.split("\n")) {
        if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)) as T);
      }
      end = buffer.indexOf("\n\n");
    }
  }
}

/** Downloads a file from the API with the user's credentials. */
export async function download(path: string, fallbackName: string): Promise<void> {
  const response = await request(path);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
