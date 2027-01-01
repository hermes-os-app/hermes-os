/** Ce que demande une touche seule, partout dans le cockpit : un lieu (son rang), les réglages, le repli de la barre, la
 *  recherche. `null` quand on écrit quelque part ou qu'une fenêtre est ouverte. */
export type ToucheRail = number | "reglages" | "replier" | "chercher" | null;

export function toucheRail(e: Pick<KeyboardEvent, "key" | "code" | "altKey" | "ctrlKey" | "metaKey" | "shiftKey" | "target">): ToucheRail {
  if (e.altKey || e.ctrlKey || e.metaKey) return null;
  if ((e.target as Element | null)?.closest?.("input, textarea, select, [contenteditable], [role=textbox]")) return null;
  if (document.querySelector("[aria-modal=true]")) return null;
  // Par la place de la touche, pas par son caractère : sur un clavier français, 1 sans majuscule écrit « & ».
  const chiffre = e.shiftKey ? null : /^(?:Digit|Numpad)([1-7])$/.exec(e.code);
  if (chiffre) return Number(chiffre[1]);
  return e.key === "," ? "reglages" : e.key === "b" ? "replier" : e.key === "/" ? "chercher" : null;
}
