// A tiny fake fetch over the fixture routes. Used only by tests.
import { vi } from "vitest";
import { routes as defaultRoutes } from "./fixtures";

export type Handler = (init?: RequestInit) => [number, unknown] | unknown;

export function installFetch(overrides: Record<string, unknown | Handler> = {}) {
  const table: Record<string, unknown | Handler> = { ...defaultRoutes, ...overrides };
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.pathname : input.url;
    const path = url.split("?")[0];
    const method = (init?.method ?? "GET").toUpperCase();
    const entry = table[`${method} ${path}`] ?? (method === "GET" ? table[path] : undefined);
    if (entry === undefined) {
      return new Response(JSON.stringify({ detail: `No fixture for ${method} ${path}` }), { status: 404 });
    }
    const out = typeof entry === "function" ? (entry as Handler)(init) : entry;
    const [status, body] = Array.isArray(out) && out.length === 2 && typeof out[0] === "number" ? (out as [number, unknown]) : [200, out];
    return new Response(body === null ? "" : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
