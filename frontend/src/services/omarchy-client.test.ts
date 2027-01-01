import { beforeEach, describe, expect, it, vi } from "vitest";
import { omarchyClient } from "./omarchy-client";

/** Guards the section-8 fix: `response.json() as Promise<T>` cast whatever
 * the server sent straight into the type system, no matter its actual
 * shape. Every method now runs the payload through a zod schema first —
 * these tests prove a malformed response is rejected loudly instead of
 * silently flowing into the UI as a mistyped value. */

const fetchMock = vi.fn();
vi.stubGlobal("fetch", fetchMock);

beforeEach(() => {
  fetchMock.mockReset();
});

describe("omarchyClient runtime validation", () => {
  it("rejects a health payload missing required fields", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({ status: "ready" }), // missing detected, cli_available, runtime, ...
    });
    await expect(omarchyClient.health()).rejects.toThrow(/Invalid response shape/);
  });

  it("rejects a capabilities payload with a wrong-typed field", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        capabilities: [
          { id: "omarchy.theme.list", kind: "reed", description: "x", argv: [], requires_human_validation: false, frontend_surface: "omarchy-center" },
        ],
      }),
    });
    await expect(omarchyClient.capabilities()).rejects.toThrow(/Invalid response shape/);
  });

  it("accepts a well-formed health payload", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        status: "ready",
        detected: true,
        cli_available: true,
        cli_path: "/usr/bin/omarchy",
        skill_available: true,
        skill_file: null,
        skill_source: null,
        hermes_home: "/home/test/.hermes",
        config_roots: [],
        protected_roots: [],
        detail: "ready",
        runtime: {
          status: "ready",
          ready: true,
          available: true,
          status_detail: "ready",
          skill_registered: true,
          cli_available: true,
          shell_available: true,
          skill_available: true,
        },
      }),
    });
    const health = await omarchyClient.health();
    expect(health.status).toBe("ready");
  });
});
