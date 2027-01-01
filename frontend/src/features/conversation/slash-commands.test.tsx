import { describe, expect, it } from "vitest";
import { matchSlashCommands, SLASH_COMMANDS, skillsToSlashCommands } from "./slash-commands";
import type { AgentSkills } from "@/services/client";

/**
 * Assistant v2 feedback round: /help and /context were added on top of the
 * original /clean, /resume, /compact set. Both wrap real, pre-existing
 * backend endpoints (GET /conversation/sessions and
 * GET /conversation/{id}/context) that had no Cockpit caller before this.
 *
 * /compact was `implemented: false` until HOS-138 bis wired the agent's
 * `/compress` through (the MCP bridge that would have carried it was
 * never actually connected — see backend/ral/adapters/prerequis_harnais.py
 * — and Hermes OS never parsed the agent's `available_commands_update`
 * notification even once it was). It now inserts the real agent command,
 * same mechanism as a skill command (`insertText`).
 */

describe("SLASH_COMMANDS", () => {
  it("includes the conversation commands, all implemented", () => {
    const cmds = SLASH_COMMANDS.map((c) => c.cmd);
    expect(cmds).toEqual(["/help", "/clean", "/resume", "/context", "/compact", "/recherche", "/web",
      "/fond", "/btw", "/objectif", "/relire", "/surveille", "/repete", "/document", "/encours", "/pages", "/securite", "/corrige"]);
    expect(SLASH_COMMANDS.every((c) => c.implemented)).toBe(true);
  });

  it("/compact inserts the agent's real /compress command", () => {
    expect(SLASH_COMMANDS.find((c) => c.cmd === "/compact")?.insertText).toBe("/compress ");
  });
});

describe("matchSlashCommands", () => {
  it("matches /help and /context by prefix", () => {
    expect(matchSlashCommands("/hel").map((c) => c.cmd)).toEqual(["/help"]);
    expect(matchSlashCommands("/con").map((c) => c.cmd)).toEqual(["/context"]);
  });

  it("returns every command for a bare slash", () => {
    expect(matchSlashCommands("/")).toHaveLength(SLASH_COMMANDS.length);
  });

  it("returns nothing once the input contains a space (no longer a command)", () => {
    expect(matchSlashCommands("/help me")).toHaveLength(0);
  });

  it("returns nothing for text that doesn't start with a slash", () => {
    expect(matchSlashCommands("help")).toHaveLength(0);
  });

  it("also matches an extra (skill) command when given one", () => {
    const skill = { cmd: "/reseau-search", label: "/reseau-search", description: "",
      icon: SLASH_COMMANDS[0].icon, implemented: true, insertText: "/reseau-search " };
    expect(matchSlashCommands("/res", [skill]).map((c) => c.cmd)).toEqual(["/resume", "/reseau-search"]);
    // The static commands are still searched alongside the extra ones.
    expect(matchSlashCommands("/hel", [skill]).map((c) => c.cmd)).toEqual(["/help"]);
  });
});

/**
 * Operator request: only the 5 conversation-management commands were ever
 * offered as slash commands — the 81 skills Hermes Agent actually has
 * installed (`backend/skills/registre.py`, exposed at GET /skills/agent)
 * never were, even though the data was already fetched elsewhere (the
 * Skills Center).
 */
describe("skillsToSlashCommands", () => {
  const agentSkills: AgentSkills = {
    total: 2,
    racine: "/hermes/skills",
    correlation_impossible: "",
    domaines: [
      {
        nom: "recherche",
        competences: [
          { nom: "Web Search", description: "Chercher sur le web",
            provenance: "systeme_intacte", provenance_preuve: "" },
        ],
      },
      {
        nom: "code",
        competences: [
          { nom: "  Refactor / Clean-up  ", description: "",
            provenance: "systeme_intacte", provenance_preuve: "" },
        ],
      },
    ],
  };

  it("slugifies each skill name into a typable command", () => {
    const cmds = skillsToSlashCommands(agentSkills).map((c) => c.cmd);
    expect(cmds).toEqual(["/web-search", "/refactor-clean-up"]);
  });

  it("selecting one inserts text rather than an empty description", () => {
    const [webSearch] = skillsToSlashCommands(agentSkills);
    expect(webSearch.insertText).toBe("/web-search ");
    expect(webSearch.description).toBe("Chercher sur le web");
  });

  it("falls back to the domain name when a skill has no description", () => {
    const [, refactor] = skillsToSlashCommands(agentSkills);
    expect(refactor.description).toBe("code");
  });

  it("returns nothing when the skills haven't loaded yet", () => {
    expect(skillsToSlashCommands(undefined)).toEqual([]);
  });
});
