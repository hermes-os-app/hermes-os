// @ts-check
/**
 * Ce qui se note pendant que le PC est éteint : gardé sur le téléphone, donné au PC dès qu'il répond, retiré une fois reçu.
 * Deux endroits : la page, et la coquille Android qui a son propre champ quand la page ne peut même pas s'ouvrir.
 */
import { V1 } from "./noyau.js";

const CLE = "hermes.mobile.hors-ligne";
/** @typedef {{ id: string, texte: string, le: number }} Phrase */

/** @param {string | null | undefined} brut @returns {Phrase[]} */
function lire(brut) {
  try {
    const d = JSON.parse(brut || "[]");
    return Array.isArray(d) ? d.filter((x) => x && typeof x.id === "string" && typeof x.texte === "string") : [];
  } catch { return []; }
}

const coquille = () => /** @type {any} */ (window).HermesAndroid ?? null;

/** @returns {Phrase[]} */
export const enAttente = () => [...lire(localStorage.getItem(CLE)), ...lire(coquille()?.enAttente?.())];

/** @param {string} texte */
export function garder(texte) {
  const phrase = { id: crypto.randomUUID(), texte: texte.trim().slice(0, 500), le: Date.now() / 1000 };
  localStorage.setItem(CLE, JSON.stringify([...lire(localStorage.getItem(CLE)), phrase]));
}

/** Seule une coupure se garde : un refus du PC est une réponse. @param {unknown} e */
export const estUneCoupure = (e) => e instanceof TypeError;

let enCours = false;
/** Donne au PC ce qui attend. @param {{ json: Function }} api @returns {Promise<{ texte: string, dit: string }[]>} */
export async function vider(api) {
  const phrases = enAttente();
  if (!phrases.length || enCours) return [];
  enCours = true;
  try {
    const r = await api.json(`${V1}/mobile/jarvis/hors-ligne`, { method: "POST", json: { entrees: phrases.slice(0, 50) } });
    const recus = new Set((r.faits ?? []).map((/** @type {any} */ f) => f.id));
    localStorage.setItem(CLE, JSON.stringify(lire(localStorage.getItem(CLE)).filter((p) => !recus.has(p.id))));
    coquille()?.recu?.(JSON.stringify([...recus]));
    return (r.faits ?? []).filter((/** @type {any} */ f) => f.dit);
  } catch { return []; } finally { enCours = false; }
}
