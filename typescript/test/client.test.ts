import { test } from "node:test";
import assert from "node:assert/strict";
import {
  AccessDeniedError, ConflictError, NotFoundError, PageNotFoundError, QuotaExceededError, RateLimitedError, ServerError, Sinapsi, ToolError,
} from "../src/index.js";
import { bodyOf, jsonResponse, makeClient, mcpText } from "./helpers.js";

test("default base URL and explicit token", () => {
  assert.equal(new Sinapsi({ token: "x" }).baseUrl, "https://sinapsi.wiki");
  assert.equal(new Sinapsi({ token: "explicit" }).token, "explicit");
});

test("private call without token fails before the network", async () => {
  const saved = process.env.SINAPSI_TOKEN;
  delete process.env.SINAPSI_TOKEN;
  try {
    const c = new Sinapsi({ fetch: (async () => { throw new Error("no request expected"); }) as typeof fetch });
    await assert.rejects(c.listSpaces(), AccessDeniedError);
  } finally {
    if (saved !== undefined) process.env.SINAPSI_TOKEN = saved;
  }
});

test("token comes from SINAPSI_TOKEN", () => {
  const saved = process.env.SINAPSI_TOKEN;
  process.env.SINAPSI_TOKEN = "from-env";
  try { assert.equal(new Sinapsi().token, "from-env"); } finally {
    if (saved === undefined) delete process.env.SINAPSI_TOKEN; else process.env.SINAPSI_TOKEN = saved;
  }
});

test("public calls send no Authorization header", async () => {
  let auth: unknown = "unset";
  const c = makeClient((url, init) => {
    auth = (init.headers as Record<string, string>).Authorization;
    assert.equal(url.pathname, "/api/v1/public/wikis");
    return jsonResponse([{ id: "geo", name: "GEO", pages: 75, tags: ["a"] }]);
  });
  const wikis = await c.listPublicWikis();
  assert.equal(wikis[0].id, "geo");
  assert.equal(auth, undefined);
});

test("searchPublic sends the query", async () => {
  const c = makeClient((url) => {
    assert.equal(url.pathname, "/api/v1/public/wikis/geo/search");
    assert.equal(url.searchParams.get("q"), "non-material damage");
    return jsonResponse([{ slug: "overview", title: "T", summary: "S" }]);
  });
  assert.equal((await c.searchPublic("geo", "non-material damage"))[0].slug, "overview");
});

test("listSpaces sends the bearer token", async () => {
  const c = makeClient((_u, init) => {
    assert.equal((init.headers as Record<string, string>).Authorization, "Bearer test-credential");
    return jsonResponse([{ id: "s1", name: "One", role: "gestisce" }]);
  });
  assert.equal((await c.listSpaces())[0].role, "gestisce");
});

for (const [status, cls] of [[401, AccessDeniedError], [403, AccessDeniedError], [402, QuotaExceededError], [500, ServerError]] as const) {
  test(`status ${status} maps to ${cls.name}`, async () => {
    const c = makeClient(() => jsonResponse({ detail: "nope" }, status));
    await assert.rejects(c.listSpaces(), (e: any) => e instanceof cls && e.status === status && e.message.includes("nope"));
  });
}

test("404 on a page is PageNotFoundError, elsewhere NotFoundError", async () => {
  const c = makeClient(() => jsonResponse({ detail: "pagina inesistente: x" }, 404), { space: "s1" });
  await assert.rejects(c.getPage("x"), PageNotFoundError);
  await assert.rejects(c.listSpaces(), (e: any) => e instanceof NotFoundError && !(e instanceof PageNotFoundError));
});

test("rate limited carries Retry-After", async () => {
  const c = makeClient(() => jsonResponse({ detail: "slow down" }, 429, { "Retry-After": "12" }));
  await assert.rejects(c.listSpaces(), (e: any) => e instanceof RateLimitedError && e.retryAfter === 12);
  const d = makeClient(() => jsonResponse({ detail: "slow" }, 429));
  await assert.rejects(d.listSpaces(), (e: any) => e instanceof RateLimitedError && e.retryAfter === undefined);
});

test("timeout becomes ConnectionFailedError", async () => {
  const c = makeClient((_u, init) => new Promise((_res, rej) => {
    init.signal!.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), { name: "AbortError" })));
  }), { timeout: 0.05 });
  await assert.rejects(c.listSpaces(), (e: any) => e.name === "ConnectionFailedError" && /timeout/.test(e.message));
});

test("confirmUse and refute bodies", async () => {
  const bodies: any[] = [];
  const c = makeClient((_u, init) => { bodies.push(bodyOf(init)); return jsonResponse({ ok: true, bumped: 1 }); }, { space: "s1" });
  await c.confirmUse(["a::0"]);
  await c.refute(["a::0"], "this is out of date");
  assert.deepEqual(bodies[0], { chunkIds: ["a::0"], worked: true });
  assert.deepEqual(bodies[1], { chunkIds: ["a::0"], worked: false, correction: "this is out of date" });
});

test("search parses section headers", async () => {
  const text =
    "[chunk id=countries/de::0 page=countries/de section=Tone of voice date=2026-12-01 via=rank weight=3]\nFirst text\n\n" +
    "[chunk id=b::1 page=b via=graph weight=0]\nSecond";
  const c = makeClient((_u, init) => {
    const b = bodyOf(init);
    assert.equal(b.params.name, "search");
    assert.deepEqual(b.params.arguments, { query: "q", space: "s1" });
    return mcpText(text);
  });
  const r = await c.search("q", { space: "s1" });
  assert.deepEqual(r.results.map((x) => x.chunkId), ["countries/de::0", "b::1"]);
  assert.equal(r.results[0].section, "Tone of voice");
  assert.equal(r.results[0].date, "2026-12-01");
  assert.equal(r.results[1].via, "graph");
  assert.equal(r.results[1].text, "Second");
});

test("MCP tool errors are mapped", async () => {
  const a = makeClient(() => mcpText("il ruolo 'interroga' non scrive: serve 'espande'", true), { space: "s1" });
  await assert.rejects(a.writePage("p", "T", "x"), AccessDeniedError);
  const b = makeClient(() => mcpText("qualcosa di strano", true), { space: "s1" });
  await assert.rejects(b.writePage("p", "T", "x"), ToolError);
});

const CONFLICT = {
  accepted: false, conflict: true, reason: "the page changed", current_version: "v2",
  changed_sections_now_say: { "p::0": "Limit\nThe limit is 25 MB." }, fix: "get_page, merge, write_page",
};

test("a rejected write throws ConflictError with the documented fields", async () => {
  const c = makeClient(() => mcpText(CONFLICT), { space: "s1" });
  await assert.rejects(c.writePage("p", "T", "x", { baseVersion: "v1" }), (e: any) =>
    e instanceof ConflictError && e.currentVersion === "v2" && e.changedSectionsNowSay["p::0"] === "Limit\nThe limit is 25 MB.");
});

class FakeSpace {
  body = "## Limit\n\nThe limit is 50 MB.";
  n = 1;
  writes: any[] = [];
  constructor(public pendingConflicts = 0) {}
  handler = (url: URL, init: RequestInit): Response => {
    if (url.pathname.endsWith("/pages/doc")) return jsonResponse({ slug: "doc", title: "Doc", body: this.body, version: `v${this.n}` });
    const call = bodyOf(init).params.arguments;
    this.writes.push(call);
    if (this.pendingConflicts > 0) {
      this.pendingConflicts--;
      this.body = this.body.includes("50") ? this.body.replace("50", "25") : this.body + "\n\nNote.";
      this.n++;
      return mcpText({ ...CONFLICT, current_version: `v${this.n}` });
    }
    if (call.base_version !== `v${this.n}`) return mcpText({ ...CONFLICT, current_version: `v${this.n}` });
    this.body = call.content;
    this.n++;
    return mcpText({ accepted: true, space: "s1", slug: "doc", version: `v${this.n}`, carried: 1, fresh: 1, retired: 0 });
  };
}

test("updatePage writes once when there is no conflict", async () => {
  const f = new FakeSpace();
  const r = await makeClient(f.handler, { space: "s1" }).updatePage("doc", (t) => t + "\n\nAdded.");
  assert.equal(r.version, "v2");
  assert.equal(r.attempts, 1);
  assert.equal(f.writes[0].base_version, "v1");
  assert.equal(f.writes[0].title, "Doc");
});

test("updatePage retries on conflict with fresh text", async () => {
  const f = new FakeSpace(1);
  const seen: string[] = [];
  const r = await makeClient(f.handler, { space: "s1" }).updatePage("doc", (t) => { seen.push(t); return t + "\n\nAdded."; }, { maxRetries: 3 });
  assert.equal(r.attempts, 2);
  assert.equal(r.version, "v3");
  assert.ok(seen[0].includes("50 MB") && seen[1].includes("25 MB"));
  assert.ok(f.body.endsWith("Added.") && f.body.includes("25 MB"));
});

test("updatePage gives up after maxRetries", async () => {
  const f = new FakeSpace(10);
  await assert.rejects(makeClient(f.handler, { space: "s1" }).updatePage("doc", (t) => t + "!", { maxRetries: 2 }), ConflictError);
  assert.equal(f.writes.length, 3);
});

test("updatePage with zero retries throws on the first conflict", async () => {
  const f = new FakeSpace(1);
  await assert.rejects(makeClient(f.handler, { space: "s1" }).updatePage("doc", (t) => t + "!", { maxRetries: 0 }), ConflictError);
  assert.equal(f.writes.length, 1);
});

test("updatePage does not write when the text is unchanged", async () => {
  const f = new FakeSpace();
  const r = await makeClient(f.handler, { space: "s1" }).updatePage("doc", (t) => t);
  assert.equal(r.unchanged, true);
  assert.equal(f.writes.length, 0);
});

test("sources are sent with the documented names", async () => {
  let got: any;
  const c = makeClient((_u, init) => { got = bodyOf(init).params.arguments; return mcpText({ accepted: true, slug: "p", version: "v9" }); }, { space: "s1" });
  await c.writePage("p", "T", "x", { sources: [{ url: "https://example.com", readOn: "2026-12-01", note: "n" }], agent: "a-1" });
  assert.deepEqual(got.sources, [{ url: "https://example.com", letta_il: "2026-12-01", nota: "n" }]);
  assert.equal(got.agent, "a-1");
});

// ---- sicurezza (14/12/2026): il token non parte mai in chiaro verso un altro computer, né segue un reindirizzamento
import { ConnectionFailedError } from "../src/index.js";

for (const url of ["http://sinapsi.wiki", "http://example.com:8080"]) {
  test(`token never sent over plain http to ${url}`, async () => {
    const c = new Sinapsi({ token: "t".repeat(24), baseUrl: url, fetch: (async () => { throw new Error("no request expected"); }) as typeof fetch });
    await assert.rejects(c.listSpaces(), ConnectionFailedError);
  });
}

for (const url of ["http://localhost:8001", "http://127.0.0.1:4205"]) {
  test(`plain http allowed for this computer: ${url}`, async () => {
    let auth = "";
    const c = new Sinapsi({ token: "t".repeat(24), baseUrl: url, fetch: (async (_u: any, init: any) => { auth = init.headers.Authorization; return jsonResponse([]); }) as typeof fetch });
    await c.listSpaces();
    assert.equal(auth, "Bearer " + "t".repeat(24));
  });
}

test("requests never follow redirects", async () => {
  let redirect = "";
  const c = new Sinapsi({ token: "x".repeat(24), fetch: (async (_u: any, init: any) => { redirect = init.redirect; return jsonResponse([]); }) as typeof fetch });
  await c.listSpaces();
  assert.equal(redirect, "error");
});

// ---- 0.1.1: writePage sends the last version this client read or wrote ("read first" on the server)
test("writePage sends the version read with getPage", async () => {
  const sent: (string | undefined)[] = [];
  const c = new Sinapsi({ token: "t".repeat(24), space: "s", fetch: (async (url: any, init: any) => {
    const u = String(url);
    if (init.method === "GET" && u.endsWith("/pages/limite")) return jsonResponse({ slug: "limite", title: "Limite", body: "x", version: "v-read" });
    if (u.endsWith("/mcp/")) {
      sent.push(JSON.parse(init.body).params.arguments.base_version);
      return mcpText({ accepted: true, slug: "limite", version: "v-written" });
    }
    return jsonResponse({ detail: "?" }, 404);
  }) as typeof fetch });
  await c.writePage("new", "New", "text");
  await c.getPage("limite");
  await c.writePage("limite", "Limite", "text");
  await c.writePage("limite", "Limite", "text 2");
  await c.writePage("limite", "Limite", "t", { baseVersion: "explicit" });
  assert.deepEqual(sent, [undefined, "v-read", "v-written", "explicit"]);
});
