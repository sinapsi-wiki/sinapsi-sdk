import { Sinapsi, type ClientOptions } from "../src/index.js";

export type Handler = (url: URL, init: RequestInit) => Response | Promise<Response>;

export function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
}

export function mcpText(payload: unknown, isError = false): Response {
  const text = typeof payload === "string" ? payload : JSON.stringify(payload);
  return jsonResponse({ jsonrpc: "2.0", id: 1, result: { content: [{ type: "text", text }], isError } });
}

export function makeClient(handler: Handler, opts: ClientOptions = {}): Sinapsi {
  const fakeFetch: typeof fetch = async (input, init) => handler(new URL(String(input)), init ?? {});
  return new Sinapsi({ token: "test-credential", baseUrl: "https://example.invalid", fetch: fakeFetch, ...opts });
}

export function bodyOf(init: RequestInit): any {
  return JSON.parse(String(init.body));
}
