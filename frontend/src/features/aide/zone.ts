/** Ce que l'opérateur désigne : le plus petit bloc qui se suffit, son titre et son texte tel qu'affiché. */
export interface Zone { titre: string; texte: string }

const BLOCS = "section, article, fieldset, table, details, dl, li, tr, form, [role=region], [role=group], [role=meter], [data-aide]";
export const TEXTE_MAX = 4000;

const net = (s: string) => s.replace(/[ \t ]+/g, " ").replace(/\s*\n\s*/g, "\n").trim();
const texteDe = (e: Element) => net((e as HTMLElement).innerText ?? e.textContent ?? "");

export function blocDe(cible: Element | null, racine: Element): Element | null {
  if (!cible || !racine.contains(cible)) return null;
  // Un bloc de deux mots n'apprend rien au modèle : on remonte jusqu'à trouver de quoi l'expliquer.
  for (let e = cible.closest(BLOCS); e && racine.contains(e) && e !== racine; e = e.parentElement?.closest(BLOCS) ?? null) {
    if (texteDe(e).length >= 24) return e;
  }
  return cible;
}

export function lireZone(e: Element): Zone {
  const nom = e.getAttribute("data-aide") || e.getAttribute("aria-label") || e.querySelector("h1, h2, h3, h4, legend, summary, caption")?.textContent || "";
  const texte = texteDe(e).slice(0, TEXTE_MAX);
  return { titre: net(nom).slice(0, 120) || texte.split("\n")[0]?.slice(0, 80) || "cette zone", texte };
}
