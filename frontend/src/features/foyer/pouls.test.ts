import { describe, expect, it } from "vitest";
import { ageMesure, extraitBriefing, libelleFraicheur, lireDisque } from "./pouls";
import type { DisqueDTO } from "@/services/client";

describe("pouls du Foyer", () => {
  it("une trame figée est dite figée, jamais « à l'instant »", () => {
    const now = Date.parse("2026-11-15T10:00:30Z");
    expect(libelleFraicheur(ageMesure(undefined, now))).toEqual({ texte: "aucune mesure reçue", figee: true });
    expect(libelleFraicheur(ageMesure("2026-11-15T10:00:29Z", now)).figee).toBe(false);
    expect(libelleFraicheur(ageMesure("2026-11-15T09:59:00Z", now))).toEqual({ texte: "mesure figée depuis 90 s", figee: true });
  });

  it("l'extrait du briefing retire le Markdown et les lignes vides", () => {
    expect(extraitBriefing("# Bonjour\n\n- **Météo** : pluie\n- Agenda vide\n- reste", 3)).toEqual(["Bonjour", "Météo : pluie", "Agenda vide"]);
    expect(extraitBriefing(null)).toEqual([]);
  });

  it("un disque non monté n'est pas dit vide", () => {
    const G = 1024 ** 3;
    const base: DisqueDTO = { nom: "sda", modele: "WDC WD20", type: "hdd", taille_octets: 2000 * G, partitions: [], utilise_octets: null, taille_mesuree_octets: 0, occupation_mesuree: false };
    expect(lireDisque(base)).toMatchObject({ type: "HDD", pct: null, texte: "2,0 Tio · non monté, non mesuré" });
    const monte = lireDisque({ ...base, type: "nvme", occupation_mesuree: true, utilise_octets: 920 * G, taille_mesuree_octets: 1000 * G,
      partitions: [{ nom: "p1", etiquette: null, systeme_fichiers: "btrfs", chiffre: true, taille_octets: 1000 * G, monte_sur: "/", utilise_octets: 920 * G, occupation_mesuree: true }] });
    expect(monte).toMatchObject({ type: "NVMe", pct: 92, plein: true, montages: "/", texte: "80 Gio libres sur 1,0 Tio" });
  });
});
