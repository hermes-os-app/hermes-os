/** Ce que ce navigateur retient, lu et écrit sans jamais casser l'écran : un stockage plein, interdit ou absent coûte la
 *  préférence, pas la page. */
export function lireStockage<T>(cle: string, defaut: T): T {
  try {
    const brut = window.localStorage.getItem(cle);
    return brut === null ? defaut : (JSON.parse(brut) as T);
  } catch {
    return defaut;
  }
}

export function ecrireStockage(cle: string, valeur: unknown): void {
  try {
    window.localStorage.setItem(cle, JSON.stringify(valeur));
  } catch { /* la préférence vit le temps de la page */ }
}
