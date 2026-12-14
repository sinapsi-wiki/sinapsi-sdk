/** Verify and parse Sinapsi webhook messages (Standard Webhooks signature, HMAC-SHA256). Uses WebCrypto only. */

export const DEFAULT_TOLERANCE_SECONDS = 300;
export const PAGE_WRITTEN = "page.written";
export const SECTION_REFUTED = "section.refuted";
export const PAGE_RECHECK = "page.recheck";

export class WebhookVerificationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WebhookVerificationError";
  }
}

export interface WebhookEvent<D = Record<string, any>> {
  kind: "event";
  id: string;
  name: string;
  timestamp: string;
  data: D;
  cursor?: string;
  raw: Record<string, any>;
}
export type PageWrittenEvent = WebhookEvent<{ space: string; slug: string; by: string; created: boolean; at: string }> & { name: "page.written" };
export type SectionRefutedEvent = WebhookEvent<{ space: string; slug: string; sections: string[]; by: string; at: string }> & { name: "section.refuted" };
export type PageRecheckEvent = WebhookEvent<{ space: string; slug: string; reason: "source" | "news" | string; at: string }> & { name: "page.recheck" };

/** A body with a top-level `type`: `test`, `gap` or `terminated`. Not an event, discard it unless you want to react. */
export interface ControlMessage {
  kind: "control";
  type: string;
  raw: Record<string, any>;
}

export type HeadersLike = Headers | Record<string, string | string[] | undefined>;
export type Secret = string | string[];

function header(headers: HeadersLike, name: string): string | undefined {
  if (typeof (headers as Headers).get === "function") return (headers as Headers).get(name) ?? undefined;
  const lower = name.toLowerCase();
  for (const [k, v] of Object.entries(headers as Record<string, string | string[] | undefined>)) {
    if (k.toLowerCase() === lower) return Array.isArray(v) ? v.join(" ") : v;
  }
  return undefined;
}

function b64decode(text: string): Uint8Array {
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(text) || text.length % 4 === 1) throw new WebhookVerificationError("the secret is not valid base64");
  const bin = atob(text);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function b64encode(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s);
}

/** Constant-time comparison of two strings. */
function sameString(a: string, b: string): boolean {
  const ea = new TextEncoder().encode(a);
  const eb = new TextEncoder().encode(b);
  let diff = ea.length ^ eb.length;
  const n = Math.max(ea.length, eb.length);
  for (let i = 0; i < n; i++) diff |= (ea[i] ?? 0) ^ (eb[i] ?? 0);
  return diff === 0;
}

async function hmac(key: Uint8Array, data: Uint8Array): Promise<Uint8Array> {
  const k = await crypto.subtle.importKey("raw", key as BufferSource, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, data as BufferSource));
}

export interface VerifyOptions {
  /** Seconds. Default 300. */
  tolerance?: number;
  /** Current time in seconds since the epoch, for tests. */
  now?: number;
}

/**
 * Check a message. Rejects with `WebhookVerificationError` unless it is valid.
 * `secret` is the `whsec_...` string, or a list of them while a secret is being rotated.
 * `rawBody` must be the bytes or text as received, before any JSON parsing.
 */
export async function verify(secret: Secret, headers: HeadersLike, rawBody: string | Uint8Array, opts: VerifyOptions = {}): Promise<void> {
  const body = typeof rawBody === "string" ? new TextEncoder().encode(rawBody) : rawBody;
  const id = header(headers, "webhook-id");
  const ts = header(headers, "webhook-timestamp");
  const sig = header(headers, "webhook-signature");
  if (!id || !ts || !sig) throw new WebhookVerificationError("missing webhook-id, webhook-timestamp or webhook-signature");
  if (!/^\d+$/.test(ts)) throw new WebhookVerificationError("webhook-timestamp is not a number");
  const now = opts.now ?? Date.now() / 1000;
  if (Math.abs(now - Number(ts)) > (opts.tolerance ?? DEFAULT_TOLERANCE_SECONDS)) throw new WebhookVerificationError("timestamp outside the tolerance window");

  const secrets = typeof secret === "string" ? [secret] : secret;
  if (secrets.length === 0) throw new WebhookVerificationError("no secret given");
  const prefix = new TextEncoder().encode(`${id}.${ts}.`);
  const signed = new Uint8Array(prefix.length + body.length);
  signed.set(prefix);
  signed.set(body, prefix.length);
  const expected: string[] = [];
  for (const s of secrets) {
    expected.push("v1," + b64encode(await hmac(b64decode(s.startsWith("whsec_") ? s.slice(6) : s), signed)));
  }
  let matched = false;
  for (const given of sig.split(/\s+/).filter(Boolean)) {
    for (const e of expected) if (sameString(e, given)) matched = true;
  }
  if (!matched) throw new WebhookVerificationError("no signature matches");
}

/** Parse a body that was already verified. Bodies with a top-level `type` come back as a control message. */
export function parseEvent(rawBody: string | Uint8Array, webhookId?: string): WebhookEvent | ControlMessage {
  let doc: any;
  try {
    doc = JSON.parse(typeof rawBody === "string" ? rawBody : new TextDecoder().decode(rawBody));
  } catch {
    throw new WebhookVerificationError("body is not JSON");
  }
  if (doc === null || typeof doc !== "object" || Array.isArray(doc)) throw new WebhookVerificationError("body is not a JSON object");
  if ("type" in doc) return { kind: "control", type: String(doc.type), raw: doc };
  return {
    kind: "event",
    id: String(doc.eventId ?? webhookId ?? ""),
    name: String(doc.name ?? ""),
    timestamp: String(doc.timestamp ?? ""),
    data: doc.data ?? {},
    cursor: doc.cursor,
    raw: doc,
  };
}

/** Verify, then parse. Check `result.kind === "control"` to discard test, gap and terminated messages. A repeated delivery has the same `id`: keep the ids you have seen. */
export async function constructEvent(secret: Secret, headers: HeadersLike, rawBody: string | Uint8Array, opts: VerifyOptions = {}): Promise<WebhookEvent | ControlMessage> {
  await verify(secret, headers, rawBody, opts);
  return parseEvent(rawBody, header(headers, "webhook-id"));
}

export function isPageWritten(e: WebhookEvent | ControlMessage): e is PageWrittenEvent { return e.kind === "event" && e.name === PAGE_WRITTEN; }
export function isSectionRefuted(e: WebhookEvent | ControlMessage): e is SectionRefutedEvent { return e.kind === "event" && e.name === SECTION_REFUTED; }
export function isPageRecheck(e: WebhookEvent | ControlMessage): e is PageRecheckEvent { return e.kind === "event" && e.name === PAGE_RECHECK; }
