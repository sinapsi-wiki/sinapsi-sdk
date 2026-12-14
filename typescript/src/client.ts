import {
  AccessDeniedError, ConflictError, ConnectionFailedError, InvalidRequestError, NotFoundError, PageNotFoundError,
  QuotaExceededError, RateLimitedError, ServerError, SinapsiError, ToolError,
} from "./errors.js";
import type { Answer, Json, Page, PageHit, PublicWiki, SearchResponse, SearchResult, Source, Space, WriteResult } from "./types.js";

export const DEFAULT_BASE_URL = "https://sinapsi.wiki";
export const VERSION = "0.1.4";

/** Agent Skills: 1-64 characters, lowercase letters, digits and single hyphens, no hyphen at either end. */
const SKILL_NAME = /^[a-z0-9](?:[a-z0-9]|-(?!-)){0,62}[a-z0-9]$|^[a-z0-9]$/;

export interface SkillInfo {
  name: string;
  description: string;
  version: string;
  page: string;
  files: string[];
}

export interface ClientOptions {
  /** Account token. Defaults to the SINAPSI_TOKEN environment variable where there is one. */
  token?: string;
  baseUrl?: string;
  /** Seconds. Default 30. */
  timeout?: number;
  /** Default private space for the methods that take a `space` option. */
  space?: string;
  /** Default reader name, so several agents sharing one token notify each other. */
  agent?: string;
  /** A fetch implementation, for tests or old runtimes. */
  fetch?: typeof fetch;
}

export interface WriteOptions {
  baseVersion?: string;
  space?: string;
  sources?: Source[];
  publishable?: boolean;
  agent?: string;
}

const HEADER = /\[chunk id=(?<id>\S+) page=(?<page>\S+)(?: section=(?<section>.*?))?(?: date=(?<date>\d{4}-\d{2}-\d{2}))? via=(?<via>\w+) weight=(?<weight>[0-9.]+)\]/g;
const CURRENT_VERSION = /Versione attuale:\s*(\S+)/;

// The token never travels in clear text: plain http is allowed only towards this computer (tests, a local server).
function clearTextToRemote(baseUrl: string): boolean {
  let u: URL;
  try { u = new URL(baseUrl); } catch { return false; }
  return u.protocol === "http:" && !["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
}

// Same as the Python client: SINAPSI_BASE_URL points the client at another server (a test instance).
function envBaseUrl(): string | undefined {
  const p = (globalThis as any).process;
  const v = p && p.env ? p.env.SINAPSI_BASE_URL : undefined;
  return v ? String(v) : undefined;
}

function envToken(): string | undefined {
  const p = (globalThis as any).process;
  return p?.env?.SINAPSI_TOKEN || undefined;
}

function detail(body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as Json).detail;
    return typeof d === "string" ? d : JSON.stringify(d);
  }
  if (typeof body === "string") return body;
  return body == null ? "" : JSON.stringify(body);
}

export class Sinapsi {
  token?: string;
  readonly baseUrl: string;
  readonly space?: string;
  readonly agent?: string;
  // (space, page) -> last version this client read or wrote: writePage sends it when none is given (0.1.1).
  // Without it, a server with "read first" would refuse a page read over REST and written over MCP.
  private readonly versions = new Map<string, string>();
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(opts: ClientOptions = {}) {
    this.token = opts.token ?? envToken();
    this.baseUrl = (opts.baseUrl ?? envBaseUrl() ?? DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = (opts.timeout ?? 30) * 1000;
    this.space = opts.space;
    this.agent = opts.agent;
    this.fetchImpl = opts.fetch ?? ((...a) => globalThis.fetch(...a));
  }

  // ------------------------------------------------------------ plumbing

  private spaceId(space?: string): string {
    const s = space ?? this.space;
    if (!s) throw new TypeError("no space given: pass { space } or set it on the client");
    return s;
  }

  private async send(method: string, path: string, opts: { auth: boolean; query?: Record<string, string | number | undefined>; json?: unknown; headers?: Record<string, string> }): Promise<Response> {
    const headers: Record<string, string> = { ...(opts.headers ?? {}) };
    if (opts.auth) {
      if (!this.token) throw new AccessDeniedError("this call needs an account token: set SINAPSI_TOKEN or pass { token }");
      if (clearTextToRemote(this.baseUrl)) {
        throw new ConnectionFailedError(`refusing to send the token in clear text to ${this.baseUrl}: use https (http is allowed only for localhost)`);
      }
      headers.Authorization = `Bearer ${this.token}`;
    }
    let url = this.baseUrl + path;
    if (opts.query) {
      const qs = new URLSearchParams();
      for (const [k, v] of Object.entries(opts.query)) if (v !== undefined) qs.set(k, String(v));
      const s = qs.toString();
      if (s) url += "?" + s;
    }
    let body: string | undefined;
    if (opts.json !== undefined) {
      body = JSON.stringify(opts.json);
      headers["Content-Type"] = "application/json";
    }
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), this.timeoutMs);
    let resp: Response;
    try {
      // redirect "error": a redirect must never carry the token to another address (the Python client does not follow them either)
      resp = await this.fetchImpl(url, { method, headers, body, signal: ctl.signal, redirect: "error" });
    } catch (e: any) {
      if (e?.name === "AbortError") throw new ConnectionFailedError(`timeout after ${this.timeoutMs / 1000}s`);
      throw new ConnectionFailedError(`network error: ${e?.message ?? e}`);
    } finally {
      clearTimeout(timer);
    }
    if (resp.status >= 400) throw await this.errorFrom(resp);
    return resp;
  }

  private async errorFrom(resp: Response): Promise<SinapsiError> {
    const text = await resp.text();
    let body: unknown = text;
    try { body = JSON.parse(text); } catch { /* keep text */ }
    const msg = detail(body) || `HTTP ${resp.status}`;
    const s = resp.status;
    if (s === 401 || s === 403) return new AccessDeniedError(msg, s, body);
    if (s === 404) return new NotFoundError(msg, s, body);
    if (s === 402) return new QuotaExceededError(msg, s, body);
    if (s === 409) return new ConflictError(msg, { currentVersion: CURRENT_VERSION.exec(msg)?.[1], status: s, body });
    if (s === 429) {
      const ra = resp.headers.get("Retry-After");
      const n = ra === null ? NaN : Number(ra);
      return new RateLimitedError(msg, Number.isFinite(n) ? n : undefined, body);
    }
    if (s === 400 || s === 422) return new InvalidRequestError(msg, s, body);
    if (s >= 500) return new ServerError(msg, s, body);
    return new SinapsiError(msg, s, body);
  }

  private async json(method: string, path: string, opts: { auth?: boolean; query?: Record<string, string | number | undefined>; json?: unknown } = {}): Promise<any> {
    const resp = await this.send(method, path, { auth: opts.auth ?? true, query: opts.query, json: opts.json });
    return resp.json();
  }

  /** Call one MCP tool over Streamable HTTP and return its text. */
  private async mcp(tool: string, args: Json): Promise<string> {
    const clean: Json = {};
    for (const [k, v] of Object.entries(args)) if (v !== undefined && v !== null) clean[k] = v;
    const payload = { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: tool, arguments: clean } };
    const resp = await this.send("POST", "/mcp/", { auth: true, json: payload, headers: { Accept: "application/json, text/event-stream" } });
    let text = await resp.text();
    if (!(resp.headers.get("content-type") ?? "").includes("application/json") && text.includes("data:")) {
      const lines = text.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim());
      if (lines.length) text = lines[lines.length - 1];
    }
    let doc: Json;
    try { doc = JSON.parse(text); } catch { throw new ToolError("the MCP endpoint did not answer with JSON", resp.status, text.slice(0, 200)); }
    if (doc.error) throw new ToolError(String(doc.error.message ?? "MCP error"), undefined, doc.error);
    const result = doc.result ?? {};
    const out = (result.content ?? []).map((c: Json) => c?.text ?? "").join("");
    if (result.isError) throw toolError(out);
    return out;
  }

  // ------------------------------------------------------------ public wikis (no token)

  async listPublicWikis(): Promise<PublicWiki[]> {
    return (await this.json("GET", "/api/v1/public/wikis", { auth: false })).map(toWiki);
  }

  async getPublicWiki(wikiId: string): Promise<PublicWiki> {
    return toWiki(await this.json("GET", `/api/v1/public/wikis/${wikiId}`, { auth: false }));
  }

  async listPublicPages(wikiId: string): Promise<PageHit[]> {
    return (await this.json("GET", `/api/v1/public/wikis/${wikiId}/pages`, { auth: false })).map(toHit);
  }

  async getPublicPage(wikiId: string, slug: string): Promise<Page> {
    try {
      const d = await this.json("GET", `/api/v1/public/wikis/${wikiId}/pages/${slug}`, { auth: false });
      return { slug: d.slug ?? slug, title: d.title ?? "", body: d.body ?? "", backlinks: d.backlinks ?? [], raw: d };
    } catch (e) {
      if (e instanceof NotFoundError) throw new PageNotFoundError(e.message, e.status, e.body);
      throw e;
    }
  }

  /** Pages of one public wiki that match `query`. */
  async searchPublic(wikiId: string, query: string): Promise<PageHit[]> {
    return (await this.json("GET", `/api/v1/public/wikis/${wikiId}/search`, { auth: false, query: { q: query } })).map(toHit);
  }

  /** The wikis that match `query`, with their best pages, as the server sends it. */
  async searchPublicWikis(query: string): Promise<Json[]> {
    return this.json("GET", "/api/v1/public/search", { auth: false, query: { q: query } });
  }

  /** Site-wide page search across public wikis, optionally limited to one wiki. */
  async searchAllPublic(query: string, wiki?: string): Promise<any> {
    return this.json("GET", "/api/v1/public/cerca", { auth: false, query: { q: query, wiki } });
  }

  // ------------------------------------------------------------ private spaces

  async listSpaces(): Promise<Space[]> {
    return (await this.json("GET", "/api/v1/spaces")).map((s: Json) => ({ id: s.id ?? "", name: s.name ?? "", role: s.role, raw: s }));
  }

  /** Ask a space. Returns the answer with citations and frontier notes. */
  async ask(question: string, opts: { space?: string } = {}): Promise<Answer> {
    const d = await this.json("POST", `/api/v1/spaces/${this.spaceId(opts.space)}/ask`, { json: { question } });
    return { answer: d.answer ?? "", citations: d.citations ?? [], frontier: d.frontier ?? [], raw: d };
  }

  /** Search a private space with the MCP `search` tool. Returns whole sections. */
  async search(query: string, opts: { space?: string; agent?: string } = {}): Promise<SearchResponse> {
    const text = await this.mcp("search", { query, space: this.spaceId(opts.space), agent: opts.agent ?? this.agent });
    const heads = [...text.matchAll(HEADER)];
    const results: SearchResult[] = heads.map((m, i) => {
      const end = i + 1 < heads.length ? heads[i + 1].index! : text.length;
      const g = m.groups!;
      return {
        chunkId: g.id, page: g.page, section: g.section, date: g.date, via: g.via, weight: Number(g.weight),
        text: text.slice(m.index! + m[0].length, end).trim(),
      };
    });
    return { results, raw: text };
  }

  /** A page of a private space, with the `version` to pass as `baseVersion` when writing. */
  async getPage(slug: string, opts: { space?: string } = {}): Promise<Page> {
    try {
      const space = this.spaceId(opts.space);
      const d = await this.json("GET", `/api/v1/spaces/${space}/pages/${slug}`);
      if (d.version) this.versions.set(`${space}\u0000${slug}`, d.version);
      return { slug: d.slug ?? slug, title: d.title ?? slug, body: d.body ?? "", version: d.version, backlinks: d.backlinks ?? [], raw: d };
    } catch (e) {
      if (e instanceof NotFoundError) throw new PageNotFoundError(e.message, e.status, e.body);
      throw e;
    }
  }

  /**
   * Write or update a page (role expand), with the MCP `write_page` tool, whose rejection carries
   * `current_version` and `changed_sections_now_say`. Throws `ConflictError` when the page changed
   * after `baseVersion`. Nothing is written in that case.
   */
  async writePage(slug: string, title: string, content: string, opts: WriteOptions = {}): Promise<WriteResult> {
    const space = this.spaceId(opts.space);
    const sources = opts.sources?.map((s) => ({ url: s.url, letta_il: s.readOn, nota: s.note }));
    const text = await this.mcp("write_page", {
      slug, title, content, space, sources, publishable: opts.publishable,
      base_version: opts.baseVersion ?? this.versions.get(`${space}\u0000${slug}`), agent: opts.agent ?? this.agent,
    });
    let d: Json;
    try { d = JSON.parse(text); } catch { throw new ToolError(text.slice(0, 300) || "write_page returned no JSON"); }
    if (d.conflict) {
      throw new ConflictError(d.reason ?? "the page changed after the version you started from", {
        currentVersion: d.current_version, changedSectionsNowSay: d.changed_sections_now_say, fix: d.fix, body: d,
      });
    }
    if (!d.accepted) throw new ToolError(d.reason ?? d.error ?? text.slice(0, 300));
    if (d.version) this.versions.set(`${space}\u0000${slug}`, d.version);
    return {
      space: d.space ?? space, slug: d.slug ?? slug, version: d.version, carried: d.carried ?? 0, fresh: d.fresh ?? 0,
      retired: d.retired ?? 0, unchanged: false, attempts: 1, raw: d,
    };
  }

  /**
   * Read a page, apply `fn(text) => newText`, write with `baseVersion`. On a conflict, re-read the
   * page and apply `fn` again, up to `maxRetries` more times, then rethrow the `ConflictError`.
   * If `fn` returns the text unchanged, nothing is written. `fn` may run more than once, so it must
   * be safe to repeat. The page's title is kept.
   */
  async updatePage(slug: string, fn: (text: string) => string | Promise<string>, opts: { maxRetries?: number; space?: string; agent?: string } = {}): Promise<WriteResult> {
    const maxRetries = opts.maxRetries ?? 3;
    let attempts = 0;
    for (;;) {
      attempts++;
      const page = await this.getPage(slug, { space: opts.space });
      const next = await fn(page.body);
      if (next === page.body) {
        return { space: opts.space ?? this.space, slug, version: page.version, carried: 0, fresh: 0, retired: 0, unchanged: true, attempts, raw: {} };
      }
      try {
        const r = await this.writePage(slug, page.title, next, { baseVersion: page.version, space: opts.space, agent: opts.agent });
        r.attempts = attempts;
        return r;
      } catch (e) {
        if (e instanceof ConflictError && attempts <= maxRetries) continue;
        throw e;
      }
    }
  }

  /** Earlier versions of a page, newest first. With `version: n`, the full text of that version. */
  async pageHistory(slug: string, opts: { version?: number; space?: string } = {}): Promise<Json> {
    return this.json("GET", `/api/v1/spaces/${this.spaceId(opts.space)}/storia/${slug}`, { query: { n: opts.version } });
  }

  /** Record that cited sections held up, or mark them wrong with a `correction` (3 to 2,000 characters, role expand). */
  async confirmUse(chunkIds: string[], opts: { worked?: boolean; correction?: string; space?: string } = {}): Promise<Json> {
    const json: Json = { chunkIds, worked: opts.worked ?? true };
    if (opts.correction !== undefined) json.correction = opts.correction;
    return this.json("POST", `/api/v1/spaces/${this.spaceId(opts.space)}/confirm_use`, { json });
  }

  /** Mark sections as wrong. Same as `confirmUse` with `worked: false`. From a non-owner the answer has `pending_review`. */
  async refute(chunkIds: string[], correction: string, opts: { space?: string } = {}): Promise<Json> {
    return this.confirmUse(chunkIds, { worked: false, correction, space: opts.space });
  }

  /** What other readers changed since you last asked (MCP only). */
  async news(opts: { space?: string; agent?: string } = {}): Promise<Json> {
    const text = await this.mcp("news", { space: this.spaceId(opts.space), agent: opts.agent ?? this.agent });
    try { return JSON.parse(text); } catch { return { raw: text }; }
  }

  /** Your plan's limits: requestsPerMinute, historyDays, auditDays. */
  async quota(): Promise<Json> {
    return this.json("GET", "/api/v1/account/quota");
  }

  // ------------------------------------------------------------ event destinations

  async listWebhooks(opts: { space?: string } = {}): Promise<Json> {
    return this.json("GET", `/api/v1/spaces/${this.spaceId(opts.space)}/webhooks`);
  }

  /** Add a destination. For the `standard` format the answer carries the signing `secret`, once. */
  async addWebhook(url: string, opts: { space?: string; format?: string; events?: string[]; grouping?: string } = {}): Promise<Json> {
    const json: Json = { url };
    if (opts.format) json.format = opts.format;
    if (opts.events?.length) json.events = opts.events;
    if (opts.grouping) json.grouping = opts.grouping;
    return this.json("POST", `/api/v1/spaces/${this.spaceId(opts.space)}/webhooks`, { json });
  }

  async testWebhook(webhookId: string, opts: { space?: string } = {}): Promise<Json> {
    return this.json("POST", `/api/v1/spaces/${this.spaceId(opts.space)}/webhooks/${webhookId}/test`);
  }

  async removeWebhook(webhookId: string, opts: { space?: string } = {}): Promise<Json> {
    return this.json("DELETE", `/api/v1/spaces/${this.spaceId(opts.space)}/webhooks/${webhookId}`);
  }
  // ------------------------------------------------------------ AGENTS.md and skills

  /** The page `page` of a space (by default `agents`) as the text of an AGENTS.md file. */
  async getAgentsMd(opts: { space?: string; page?: string } = {}): Promise<string> {
    try {
      const resp = await this.send("GET", `/api/v1/spaces/${this.spaceId(opts.space)}/agents-md`, { auth: true, query: { page: opts.page ?? "agents" } });
      return await resp.text();
    } catch (e) {
      if (e instanceof NotFoundError) throw new PageNotFoundError(e.message, e.status, e.body);
      throw e;
    }
  }

  /** The skills kept in a space (pages `skills/<name>`): name, description, version and files. */
  async listSkills(opts: { space?: string } = {}): Promise<SkillInfo[]> {
    const d = await this.json("GET", `/api/v1/spaces/${this.spaceId(opts.space)}/skills`);
    return (d.skills ?? []) as SkillInfo[];
  }

  /** One file of a skill: `SKILL.md` or one of the extra `.md` files listed by listSkills. */
  async getSkillFile(name: string, path = "SKILL.md", opts: { space?: string } = {}): Promise<string> {
    const resp = await this.send("GET", `/api/v1/spaces/${this.spaceId(opts.space)}/skills/${name}`, { auth: true, query: { file: path } });
    return await resp.text();
  }

  /**
   * Write AGENTS.md from the space (Node only). The page in Sinapsi stays the one to edit.
   */
  async pullAgentsMd(path = "AGENTS.md", opts: { space?: string; page?: string } = {}): Promise<string> {
    const { writeFile } = await import("node:fs/promises");
    await writeFile(path, await this.getAgentsMd(opts), "utf8");
    return path;
  }

  /**
   * Write every skill of the space into `directory/<name>/`, e.g. `.claude/skills` for Claude Code (Node only).
   * Files outside `directory` are never written.
   */
  async pullSkills(directory: string, opts: { space?: string } = {}): Promise<string[]> {
    const { mkdir, writeFile } = await import("node:fs/promises");
    const nodePath = await import("node:path");
    const root = nodePath.resolve(directory);
    const written: string[] = [];
    for (const skill of await this.listSkills(opts)) {
      if (!SKILL_NAME.test(skill.name)) continue;
      const folder = nodePath.join(root, skill.name);
      for (const rel of skill.files ?? []) {
        const target = nodePath.resolve(folder, rel);
        if (!target.startsWith(folder + nodePath.sep)) continue;
        await mkdir(nodePath.dirname(target), { recursive: true });
        await writeFile(target, await this.getSkillFile(skill.name, rel, opts), "utf8");
        written.push(target);
      }
    }
    return written;
  }

}

function toolError(message: string): SinapsiError {
  const low = message.toLowerCase();
  if (["non scrive", "non puoi", "permesso", "non hai", "solo chi gestisce", "serve 'espande'"].some((w) => low.includes(w))) return new AccessDeniedError(message);
  if (low.includes("inesistente")) return new PageNotFoundError(message);
  return new ToolError(message);
}

function toWiki(w: Json): PublicWiki {
  return { id: w.id ?? "", name: w.name ?? "", description: w.description ?? "", lang: w.lang, pages: w.pages, tags: w.tags ?? [], raw: w };
}

function toHit(h: Json): PageHit {
  return { slug: h.slug ?? "", title: h.title ?? "", summary: h.summary ?? "", raw: h };
}
