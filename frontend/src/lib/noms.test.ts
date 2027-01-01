import { describe, expect, it } from "vitest";
import { nomModele, pluriel } from "./noms";

/** L'écran affichait les identifiants de fichiers ; ces noms sont ceux du catalogue réel du 2026-12-23. */
describe("nomModele", () => {
  it.each([
    ["tiel-coder-35b-a3b-mtp", "Tiel Coder 35 Md"],
    ["qwen4-35b-a3b-compact-1m", "Qwen 4 35 Md compact · 1 M"],
    ["agent-venus-35b-1m", "Agent Venus 35 Md · 1 M"],
    ["swift-heretic-35b-512k", "Swift Heretic 35 Md · 512 k"],
    ["qwen3.8-flash-gyro-s-262k", "Qwen 3.8 Flash Gyro · 262 k"],
    ["bonsai2.5-27b-jarvis", "Bonsai 2.5 27 Md voix de Hermes"],
    ["lfm3-1.7b-agents", "LFM 3 1,7 Md agents"],
    ["wevisone-vl-4b", "WeVisOne vision 4 Md"],
  ])("%s", (tag, attendu) => expect(nomModele(tag)).toBe(attendu));

  it("deux fenêtres du même modèle restent distinctes", () => {
    expect(nomModele("qwen3.8-flash-gyro-s-131k")).not.toBe(nomModele("qwen3.8-flash-gyro-s-262k"));
  });
  it("un nom inconnu reste lisible, jamais vide", () => {
    expect(nomModele("truc")).toBe("truc");
    expect(nomModele(null)).toBe("Aucun modèle");
  });
});

describe("pluriel", () => {
  it("accorde", () => {
    expect(pluriel(0, "tâche")).toBe("0 tâche");
    expect(pluriel(1, "tâche")).toBe("1 tâche");
    expect(pluriel(2, "travail", "travaux")).toBe("2 travaux");
  });
});
