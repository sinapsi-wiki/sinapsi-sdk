import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import {
  WebhookVerificationError, constructEvent, isPageRecheck, isPageWritten, isSectionRefuted, verify,
} from "../src/index.js";

const KEY = Buffer.from(Array.from({ length: 24 }, (_, i) => i));
const OLD_KEY = Buffer.from(Array.from({ length: 24 }, (_, i) => 100 + i));
const SECRET = "whsec_" + KEY.toString("base64");
const OLD_SECRET = "whsec_" + OLD_KEY.toString("base64");
const NOW = 1_800_000_000;

// Signing with node:crypto here, so the test does not share code with the library.
function sign(key: Buffer, id: string, ts: number, body: string): string {
  return "v1," + createHmac("sha256", key).update(`${id}.${ts}.${body}`).digest("base64");
}

function make(obj: unknown, opts: { key?: Buffer; ts?: number; id?: string } = {}) {
  const body = JSON.stringify(obj);
  const id = opts.id ?? "evt_1";
  const ts = opts.ts ?? NOW;
  return { body, headers: { "Webhook-Id": id, "Webhook-Timestamp": String(ts), "Webhook-Signature": sign(opts.key ?? KEY, id, ts, body) } as Record<string, string> };
}

const event = (name: string, data: object) => ({ eventId: "evt_1", name, timestamp: "2026-12-10T14:31:05+00:00", data, cursor: "c" });

test("valid page.written", async () => {
  const m = make(event("page.written", { space: "s", slug: "piano", by: "collaborator", created: false, at: "t" }));
  const ev = await constructEvent(SECRET, m.headers, m.body, { now: NOW });
  assert.ok(isPageWritten(ev));
  if (isPageWritten(ev)) {
    assert.equal(ev.data.slug, "piano");
    assert.equal(ev.data.created, false);
    assert.equal(ev.id, "evt_1");
    assert.equal(ev.cursor, "c");
  }
});

test("section.refuted and page.recheck", async () => {
  let m = make(event("section.refuted", { space: "s", slug: "p", sections: ["p::0"], by: "owner", at: "t" }));
  let ev = await constructEvent(SECRET, m.headers, m.body, { now: NOW });
  assert.ok(isSectionRefuted(ev) && ev.data.sections[0] === "p::0");
  m = make(event("page.recheck", { space: "s", slug: "p", reason: "source", at: "t" }));
  ev = await constructEvent(SECRET, m.headers, m.body, { now: NOW });
  assert.ok(isPageRecheck(ev) && ev.data.reason === "source");
});

for (const kind of ["test", "gap", "terminated"]) {
  test(`control message ${kind}`, async () => {
    const m = make({ type: kind });
    const msg = await constructEvent(SECRET, m.headers, m.body, { now: NOW });
    assert.equal(msg.kind, "control");
    if (msg.kind === "control") assert.equal(msg.type, kind);
  });
}

test("tampered body is rejected", async () => {
  const m = make(event("page.written", {}));
  await assert.rejects(verify(SECRET, m.headers, m.body + " ", { now: NOW }), WebhookVerificationError);
});

test("wrong secret is rejected", async () => {
  const m = make(event("page.written", {}), { key: OLD_KEY });
  await assert.rejects(verify(SECRET, m.headers, m.body, { now: NOW }), WebhookVerificationError);
});

test("expired and future timestamps are rejected, the edge is accepted", async () => {
  let m = make(event("page.written", {}), { ts: NOW - 301 });
  await assert.rejects(verify(SECRET, m.headers, m.body, { now: NOW }), /tolerance/);
  m = make(event("page.written", {}), { ts: NOW + 301 });
  await assert.rejects(verify(SECRET, m.headers, m.body, { now: NOW }), WebhookVerificationError);
  m = make(event("page.written", {}), { ts: NOW - 300 });
  await verify(SECRET, m.headers, m.body, { now: NOW });
});

test("custom tolerance", async () => {
  const m = make(event("page.written", {}), { ts: NOW - 50 });
  await assert.rejects(verify(SECRET, m.headers, m.body, { now: NOW, tolerance: 10 }), WebhookVerificationError);
});

test("rotated secret: either works", async () => {
  for (const key of [KEY, OLD_KEY]) {
    const m = make(event("page.written", {}), { key });
    await verify([SECRET, OLD_SECRET], m.headers, m.body, { now: NOW });
  }
});

test("multiple signatures in the header", async () => {
  const m = make(event("page.written", {}));
  const other = sign(OLD_KEY, "evt_1", NOW, m.body);
  m.headers["Webhook-Signature"] = other + " " + m.headers["Webhook-Signature"];
  await verify(SECRET, m.headers, m.body, { now: NOW });
  m.headers["Webhook-Signature"] = other + " v1,AAAA";
  await assert.rejects(verify(SECRET, m.headers, m.body, { now: NOW }), WebhookVerificationError);
});

test("missing headers and bad timestamp", async () => {
  const m = make(event("page.written", {}));
  for (const name of ["Webhook-Id", "Webhook-Timestamp", "Webhook-Signature"]) {
    const bad = { ...m.headers };
    delete bad[name];
    await assert.rejects(verify(SECRET, bad, m.body, { now: NOW }), WebhookVerificationError);
  }
  await assert.rejects(verify(SECRET, { ...m.headers, "Webhook-Timestamp": "yesterday" }, m.body, { now: NOW }), WebhookVerificationError);
});

test("works with a Headers object and lowercase names", async () => {
  const m = make(event("page.written", {}));
  const h = new Headers();
  for (const [k, v] of Object.entries(m.headers)) h.set(k.toLowerCase(), v);
  await verify(SECRET, h, m.body, { now: NOW });
});

test("body as bytes, and unknown event names still parse", async () => {
  const m = make(event("page.moved", { space: "s" }));
  const ev = await constructEvent(SECRET, m.headers, new TextEncoder().encode(m.body), { now: NOW });
  assert.equal(ev.kind, "event");
  if (ev.kind === "event") assert.equal(ev.name, "page.moved");
});
