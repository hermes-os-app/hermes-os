import { carte } from "./cadence";

/** WebGL2 calculé par la carte graphique. Sans elle, ou après une perte de contexte, chaque scène garde son repli. */
let reponse: boolean | undefined;
export function carteDisponible(): boolean {
  if (reponse === undefined) {
    try { const c = carte(); reponse = !!c && !c.logiciel; } catch { reponse = false; }
  }
  return reponse;
}
export function carteEnPanne() { reponse = false; }
