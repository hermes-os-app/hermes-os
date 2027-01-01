import { describe, expect, it } from "vitest";
import { ALLURES, activiteDOutil, detailDOutil, modeleDEtape } from "./orbe-allures";

// L'orbe doit montrer ce que le tour fait vraiment (2026-10-08) : une
// suppression qui s'afficherait « écrit un fichier » ou une écriture Omarchy
// qui s'afficherait « réfléchit » mentirait à l'opérateur.
describe("l'activité qu'un outil révèle", () => {
  it("une suppression n'est pas une écriture", () => {
    expect(activiteDOutil("mcp_hermes-ollama_files_delete")).toBe("suppression");
  });
  it("les outils Omarchy sont lus ou écrits, avec Omarchy dans le détail", () => {
    expect(activiteDOutil("mcp__hermes_ollama__omarchy_config_write")).toBe("ecriture_fichier");
    expect(activiteDOutil("mcp__hermes_ollama__omarchy_layout")).toBe("lecture");
    expect(detailDOutil("omarchy_config_write", { relative_path: ".config/hypr/autostart.lua" }))
      .toBe("Omarchy · autostart.lua");
  });
  it("terminal, vérification, web, mémoire, compactage", () => {
    expect(activiteDOutil("terminal")).toBe("execution");
    expect(activiteDOutil("verification_run")).toBe("verification");
    expect(activiteDOutil("web_search")).toBe("recherche");
    expect(activiteDOutil("memory")).toBe("memoire");
    expect(activiteDOutil("compress_context")).toBe("compactage");
  });
});

describe("l'étape annoncée par le serveur", () => {
  it("donne le modèle préparé, même s'il s'appelle « compact » (2026-12-26)", () => {
    expect(modeleDEtape("mise en service de qwen4-35b-a3b-compact-1m (1 048 576 jetons de contexte)")).toBe("qwen4-35b-a3b-compact-1m");
    expect(modeleDEtape("réservation de la carte pour qwen4-35b-a3b-compact-1m")).toBe("qwen4-35b-a3b-compact-1m");
    expect(modeleDEtape("envoi à un service")).toBe("");
  });
});

describe("les couleurs qui demandent l'œil", () => {
  it("un accord en attente est doré, un refus et une erreur rouges", () => {
    expect(ALLURES.accord.couleur).toBe("text-hermes-gold");
    expect(ALLURES.refuse.couleur).toBe("text-hermes-red");
    expect(ALLURES.erreur.couleur).toBe("text-hermes-red");
  });
});
