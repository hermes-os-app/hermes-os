/** La géométrie du canevas, sans React : placements, cadrages et visibilité se testent sans navigateur.
 *
 *  Depuis le 2026-12-23, la hauteur d'un tableau vient de la fenêtre et non de son contenu (qui défile dedans). Avant, le
 *  cadrage attendait que chaque contenu se mesure, puis le recentrage était annulé par la mesure suivante : l'Arsenal
 *  restait ouvert à 23 %, illisible. */

export interface Place { x: number; y: number; w: number; replie: boolean }
export type Disposition = Record<string, Place>;
export interface Cadre { w: number; h: number }
export interface VueCanevas { x: number; y: number; s: number }

const PAS = 20;
export const TETE = 48;
/** Sous cette échelle, le texte courant (14 px) passe sous 8 px : le tableau ne montre plus que son titre et son chiffre. */
export const SEUIL_LOIN = 0.55;
/** Un tableau s'ouvre à 100 %, et jamais sous 70 % : au-delà de la largeur, on glisse. */
export const ECHELLE_MINI = 0.7;
const BORD = 24;

export const accroche = (v: number) => Math.round(v / PAS) * PAS;

/** La plus grande hauteur d'un tableau : ce qui tient à l'écran à 100 %, sans dépasser 1 000 px sur un très grand écran. */
export function hauteurMax(cadre: Cadre): number {
  return Math.min(1000, Math.max(420, cadre.h - 2 * BORD));
}

/** Les tableaux en colonnes, chacun sous le précédent. */
export function placer(places: Disposition, hauteur: (id: string) => number, colonnes: readonly (readonly string[])[]): Disposition {
  const nouvelle = { ...places };
  let x = 80;
  for (const col of colonnes) {
    let y = 80, w = 0;
    for (const id of col.filter((i) => i in nouvelle)) {
      nouvelle[id] = { ...nouvelle[id], x, y };
      y += accroche((nouvelle[id].replie ? TETE : hauteur(id)) + 60);
      w = Math.max(w, nouvelle[id].w);
    }
    x += accroche(w + 120);
  }
  return nouvelle;
}

/** Un tableau en entier, à 100 % si sa largeur tient, collé en haut quand il remplit la hauteur. */
export function cadrerTableau(p: Place, h: number, cadre: Cadre): VueCanevas {
  const s = Math.min(1, Math.max(ECHELLE_MINI, (cadre.w - 2 * BORD) / p.w));
  const largeur = p.w * s;
  const x = largeur <= cadre.w - 2 * BORD ? (cadre.w - largeur) / 2 : BORD;
  return { s, x: x - p.x * s, y: Math.max(BORD, (cadre.h - h * s) / 2) - p.y * s };
}

/** Tout le plan d'un coup d'œil. */
export function cadrerTout(places: readonly { place: Place; h: number }[], cadre: Cadre): VueCanevas {
  const x0 = Math.min(...places.map(({ place }) => place.x)), y0 = Math.min(...places.map(({ place }) => place.y));
  const x1 = Math.max(...places.map(({ place }) => place.x + place.w)), y1 = Math.max(...places.map(({ place, h }) => place.y + h));
  const s = Math.min(1, (cadre.w - 2 * BORD) / (x1 - x0), (cadre.h - 2 * BORD) / (y1 - y0));
  return { s, x: (cadre.w - (x1 - x0) * s) / 2 - x0 * s, y: (cadre.h - (y1 - y0) * s) / 2 - y0 * s };
}

/** Le tableau touche-t-il l'écran ? Seuls ceux-là montent leur contenu : l'Arsenal en montait 7 447 éléments d'un coup. */
export function estVisible(p: Place, h: number, vue: VueCanevas, cadre: Cadre): boolean {
  const gauche = p.x * vue.s + vue.x, haut = p.y * vue.s + vue.y;
  return gauche < cadre.w && gauche + p.w * vue.s > 0 && haut < cadre.h && haut + h * vue.s > 0;
}
