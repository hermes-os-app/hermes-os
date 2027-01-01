import { FORMES_NUEE, REPONSE_EN_COURS, type EtatOperateur, type FormeNuee } from "@/lib/operateur-etats";
import type { TravailModele } from "@/hooks/use-travaux-modeles";

/** Les gestes de la Nuée de la barre dessinée sans carte graphique, repli de la vraie figure depuis le 2026-12-30. Chacun se reconnaît sans lire : la tête se remplit pendant un chargement,
 *  un faisceau la balaie quand elle cherche, des étincelles en partent quand elle forge. */
export type Geste = "repos" | "charge" | "pense" | "cherche" | "lit" | "forge" | "execute" | "ecrit" | "parle" | "ecoute"
  | "image" | "equipe" | "attend" | "fini" | "defaut";

export type Braise = { i: number; j: number; l: number; z: number };

const fr = (v: number) => v - Math.floor(v);

/** Éclat, décalage et présence d'un grain, à la seconde `s`. */
export function braise(g: Geste, p: Braise, s: number): [e: number, dx: number, dy: number, a: number] {
  const { i, j } = p, z = Math.abs(p.z);
  switch (g) {
    case "charge": return [78 - j < (s * 22) % 100 ? 0.8 : 0, 0, 0, 1];
    case "pense": return [0.5 + 0.5 * Math.sin(s * 2.4 - j * 0.13 + i * 0.05), 0, 0, 1];
    case "cherche": return [Math.max(0.15, 1 - Math.abs(i - 26 - 30 * Math.sin(s * 1.6)) / 7), 0, 0, 1];
    case "lit": { const b = (s * 26) % 90; return [j < b ? Math.max(0.22, 1 - (b - j) / 12) : 0.1, 0, 0, 1]; }
    case "forge": {
      const q = fr(s * 1.6 + z);
      return z > 0.86 ? [1 - q, (p.z > 0 ? 1 : -1) * q * 13, -q * 26, 1] : [0.35 + 0.3 * z, 0, 0, 1];
    }
    case "execute": { const q = fr(s * 1.7); return [Math.max(0.2, 1 - q * 1.5), 0, q < 0.12 ? 2 : 0, 1]; }
    case "ecrit": { const q = fr(s * 0.5 + z); return [0.3 + 0.7 * Math.max(0, 1 - Math.abs(j / 78 - (1 - q)) * 4), 0, z > 0.9 ? -q * 20 : 0, 1]; }
    case "parle": {
      const v = Math.abs(Math.sin(s * 2.3));
      return [0.35 + 0.5 * Math.abs(Math.sin(s * 7 + j * 0.5)) * v, Math.sin(s * 14 + j * 0.6) * 1.1 * v, 0, 1];
    }
    // Des anneaux qui se resserrent vers l'oreille : le son entre, au lieu de sortir.
    case "ecoute": return [0.25 + 0.6 * Math.pow(0.5 + 0.5 * Math.sin(s * 3 + Math.hypot(i - 46, (j - 34) * 0.9) * 0.42), 3), 0, 0, 1];
    case "image": { const q = (s * 0.22) % 1.25; return [z < q ? 0.35 + Math.max(0, 1 - (q - z) * 7) * 0.6 : 0, 0, 0, z < q ? 1 : 0.12]; }
    case "equipe": {
      let e = 0;
      [[14, 22], [38, 34], [24, 60]].forEach(([u, v], n) => { e = Math.max(e, (1 - Math.hypot(i - u, (j - v) * 0.8) / 15) * (0.7 + 0.3 * Math.sin(s * 3 + n * 2.1))); });
      return [e, 0, 0, 1];
    }
    case "attend": return [0.25 + 0.25 * Math.sin(s * 1.5), 0, 0, 1];
    case "fini": return [Math.max(0, 1 - (s % 4) / 2.2), 0, 0, 1];
    case "defaut": { const q = Math.max(0, Math.sin(s * 1.4)); return [0.6, p.z * 13 * q, z * 9 * q, 1]; }
    default: return [0, 0, 0, 1];
  }
}

const PAR_ETAT: Record<EtatOperateur, Geste> = {
  repos: "repos", lancement: "charge", reflexion: "pense", lecture: "lit", ecriture: "ecrit", verification: "lit", tests: "execute",
  reussite: "fini", chargement: "charge", debordement: "defaut", defaut: "defaut", alerte: "defaut", decision: "attend",
  ecoute: "ecoute", parole: "parle", compaction: "cherche", indexation: "cherche", evolution: "forge", miseajour: "charge",
  routine: "execute", competence: "lit", delegation: "equipe",
};
const PAR_VUE: Record<string, Geste> = {
  models: "execute", catalogue: "execute", studio: "image", neural: "cherche", factory: "forge", dashboard: "execute", conversation: "pense", garde: "charge", voice: "repos",
};

/** Ce que la Nuée joue. Ce que l'agent fait à la seconde près l'emporte ; à défaut, le travail qui tient un modèle. */
export function gesteDe(etat: EtatOperateur, travaux: TravailModele[]): Geste {
  const t = travaux[0];
  // Un banc dont le modèle attend la carte est déjà « en tests » pour le registre : la barre montre l'attente.
  if (etat !== "repos" && !(etat === "tests" && t?.etat === "attend")) return PAR_ETAT[etat];
  if (!t) return "repos";
  return t.etat === "attend" ? "attend" : t.etat === "refuse" ? "defaut" : t.etat === "reserve" ? "repos" : PAR_VUE[t.vue] ?? "pense";
}

/** La forme de chaque lieu quand seul le travail qui tient un modèle est connu. */
const FORME_PAR_VUE: Record<string, FormeNuee> = {
  models: "forge", catalogue: "forge", studio: "forge", neural: "cherche", factory: "forge", dashboard: "forge", conversation: "reflechit", garde: "forge", voice: "repos",
};

/** La forme de la vraie Nuée, avec la même priorité que `gesteDe` et les mêmes formes que Jarvis pour les mêmes gestes. */
export function formeDuRail(etat: EtatOperateur, signal: string, travaux: TravailModele[]): FormeNuee {
  const t = travaux[0];
  if (etat !== "repos" && !(etat === "tests" && t?.etat === "attend")) {
    if (etat === "ecriture" && signal === REPONSE_EN_COURS) return "parle";
    if (etat === "lecture" && /web|browser/i.test(signal)) return "cherche";
    return FORMES_NUEE[etat];
  }
  if (!t || t.etat === "reserve") return "repos";
  return t.etat === "attend" ? "ecoute" : t.etat === "refuse" ? "alerte" : FORME_PAR_VUE[t.vue] ?? "reflechit";
}
