// L'application Android ne se met pas à jour avec la page : elle, si. La page, toujours récente, compare et prévient.
import { h } from "./rendu.js";

/** Les applications d'avant la 1.4 ne savent pas dire leur numéro. */
const SANS_NUMERO = 3;

/** @returns {Promise<{version: number, nom: string} | null>} ce qui est à installer, sinon rien */
export async function nouvelleVersion(/** @type {any} */ pont, lire = fetch) {
  if (!pont) return null;
  try {
    const r = await lire("/mobile/jarvis.json", { cache: "no-store" });
    if (!r.ok) return null;
    const f = await r.json();
    const la = typeof pont.version === "function" ? Number(pont.version()) : SANS_NUMERO;
    return Number(f.version) > la ? { version: Number(f.version), nom: String(f.nom) } : null;
  } catch { return null; } // PC éteint, ou aucune application construite ici
}

/** @param {any} pont @param {{version: number, nom: string}} v */
export function installer(pont, v) {
  // Une ancienne application ne sait que montrer une adresse : le navigateur télécharge, Android propose l'installation.
  if (typeof pont.mettreAJour === "function") pont.mettreAJour();
  else pont.ouvrirExterne(`${location.origin}/mobile/jarvis.apk?v=${v.version}`);
}

/** Un avis par ouverture : « Plus tard » le ferme jusqu'à la prochaine. */
export async function avertir(/** @type {any} */ pont, lire = fetch) {
  const v = await nouvelleVersion(pont, lire);
  if (!v || document.querySelector(".avis-version")) return null;
  const texte = h("span", { role: "status" }, `La version ${v.nom} de l'application est prête.`);
  const oui = h("button", { class: "principal", onclick: () => installer(pont, v) }, "Mettre à jour");
  const avis = h("div", { class: "avis-version" }, texte, h("div", { class: "rang" }, oui, h("button", { onclick: () => avis.remove() }, "Plus tard")));
  /** @type {any} */ (window).hermesMaj = (/** @type {string} */ t) => { texte.textContent = t; };
  document.body.append(avis);
  return avis;
}
