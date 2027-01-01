/** Les notifications traduisent un événement publié, sans rien en déduire :
 *  « vérifiée » seulement si le backend a posé `qualite: verifiee`. */
import { describe, expect, it } from "vitest";
import { traduire } from "./notifications-legeres";
import type { SystemEvent } from "@/types/hermes";

const ev = (type: string, payload: Record<string, unknown>): SystemEvent => ({
  id: type, type, source: "t", severity: "INFO", payload, timestamp: "",
});

describe("traduire", () => {
  it("ne dit vérifiée que sur le verdict du backend", () => {
    expect(traduire(ev("mission.completed", { failed: 0, qualite: "verifiee" }))?.titre).toBe("Mission terminée et vérifiée");
    expect(traduire(ev("mission.completed", { failed: 0 }))?.titre).toBe("Mission terminée");
    expect(traduire(ev("mission.completed", { failed: 0 }))?.corps).toContain("non vérifiée");
    expect(traduire(ev("mission.completed", { failed: 0, qualite: "contredite" }))?.ton).toBe("erreur");
    expect(traduire(ev("mission.completed", { failed: 2, qualite: "verifiee" }))?.ton).toBe("erreur");
  });

  it("signale blocage, accord et échec, et ignore le reste", () => {
    expect(traduire(ev("mission.stagnation", {}))?.titre).toBe("Mission bloquée");
    expect(traduire(ev("approval.requested", { action_type: "file_write" }))?.corps).toBe("file_write");
    expect(traduire(ev("execution.failed", { reason: "timeout" }))?.corps).toBe("timeout");
    expect(traduire(ev("system.metrics", {}))).toBeNull();
  });
});
