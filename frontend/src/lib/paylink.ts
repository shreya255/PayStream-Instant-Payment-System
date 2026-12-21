/** Payment links and the QR codes that carry them. */

export const HANDLE_RE = /^[a-z0-9](?:[a-z0-9._-]{1,30})[a-z0-9]$/;
const NOTE_MAX = 140;

export interface PayRequest {
  to: string;
  amountCents?: number;
  note?: string;
}

export function normaliseHandle(text: string): string {
  return text.trim().toLowerCase().replace(/^@/, "");
}

export function buildPayUrl(origin: string, req: PayRequest): string {
  const url = new URL("/pay", origin);
  url.searchParams.set("to", req.to);
  if (req.amountCents) url.searchParams.set("amount", String(req.amountCents));
  if (req.note) url.searchParams.set("note", req.note.slice(0, NOTE_MAX));
  return url.toString();
}

/** Reads ?to=&amount=&note= query parameters. Returns null if `to` isn't a valid handle. */
export function readPayParams(params: URLSearchParams): PayRequest | null {
  const to = normaliseHandle(params.get("to") ?? "");
  if (!HANDLE_RE.test(to)) return null;
  const req: PayRequest = { to };
  const amount = params.get("amount");
  if (amount && /^\d{1,11}$/.test(amount) && Number(amount) > 0) req.amountCents = Number(amount);
  const note = params.get("note")?.replace(/\s+/g, " ").trim();
  if (note) req.note = note.slice(0, NOTE_MAX);
  return req;
}

export type ScanResult = { ok: true; request: PayRequest } | { ok: false; reason: string };

/**
 * What a scanned QR code says. Only PayStream links from this site and bare handles
 * are accepted, so a code can't send the payer to another website.
 */
export function parseScanned(text: string, origin: string): ScanResult {
  const raw = text.trim();
  if (HANDLE_RE.test(normaliseHandle(raw)) && !raw.includes("/")) {
    return { ok: true, request: { to: normaliseHandle(raw) } };
  }
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return { ok: false, reason: "This QR code isn't a PayStream payment code." };
  }
  if (url.origin !== origin || url.pathname !== "/pay") {
    return { ok: false, reason: "This QR code points somewhere other than PayStream, so it wasn't opened." };
  }
  const request = readPayParams(url.searchParams);
  return request
    ? { ok: true, request }
    : { ok: false, reason: "This payment code has no valid PayStream handle." };
}

/** Query string for the send page, from a payment request. */
export function sendSearch(req: PayRequest): string {
  const params = new URLSearchParams({ to: req.to });
  if (req.amountCents) params.set("amount", String(req.amountCents));
  if (req.note) params.set("note", req.note);
  return `?${params}`;
}
