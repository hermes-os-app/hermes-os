// @ts-check
/**
 * Le thème Omarchy du bureau, porté sur le téléphone.
 *
 * Même route et même traduction que le pont du Cockpit
 * (`omarchy-theme-bridge.tsx` → `variablesDePalette`, transpilée dans
 * `omarchy-palette.js`) : changer de thème sur Omarchy repeint le téléphone
 * au relevé suivant, sans qu'aucune couleur soit dupliquée ici.
 *
 * La dernière palette est gardée localement pour que l'ouverture ne flashe
 * pas aux couleurs SODIUM avant la première réponse — c'est une préférence
 * d'affichage, pas un état de Hermes : le serveur la remplace dès qu'il répond.
 */
import { V1 } from "./noyau.js";
import { variablesDePalette } from "./omarchy-palette.js";

const CLE = "hermes.mobile.palette";
const PERIODE_MS = 20_000;

/** @typedef {{ theme?: string, mode?: string, colors: Record<string, string>, available?: boolean }} Palette */

/** @param {Palette} palette */
function appliquer(palette) {
  const racine = document.documentElement;
  for (const [nom, valeur] of Object.entries(variablesDePalette(palette))) {
    if (valeur) racine.style.setProperty(nom, valeur);
    else racine.style.removeProperty(nom);
  }
  racine.dataset.theme = palette.theme ?? "";
  const fond = palette.colors.background || palette.colors.dark_background;
  if (fond) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", fond);
}

/**
 * @param {{ json(chemin: string): Promise<any> }} client
 * @param {(theme: string) => void} [surTheme]
 */
export function suivreTheme(client, surTheme) {
  try {
    const garde = JSON.parse(localStorage.getItem(CLE) || "null");
    if (garde?.colors) {
      appliquer(garde);
      surTheme?.(garde.theme ?? "");
    }
  } catch { /* palette gardée illisible : on attend le serveur */ }

  let empreinte = "";
  const relever = async () => {
    try {
      /** @type {Palette} */
      const p = await client.json(`${V1}/bridge/omarchy/theme/colors`);
      if (!p?.available || !p.colors) return;
      const e = JSON.stringify(p.colors);
      if (e === empreinte) return;
      empreinte = e;
      appliquer(p);
      localStorage.setItem(CLE, JSON.stringify({ theme: p.theme, colors: p.colors }));
      surTheme?.(p.theme ?? "");
    } catch { /* hors ligne : on garde les couleurs en place */ }
  };
  void relever();
  const minuteur = setInterval(() => {
    if (document.visibilityState === "visible") void relever();
  }, PERIODE_MS);
  return { relever, arreter: () => clearInterval(minuteur) };
}
