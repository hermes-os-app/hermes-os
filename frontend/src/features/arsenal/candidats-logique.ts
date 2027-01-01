/** Le briefing est écrit pour être lu à voix haute : « deux point zéro », « G G U F ». Seuls les noms propres y restent intacts. */
const PAS_UN_MODELE = /^(Hugging|Hermes|Omarchy|Steam|Epic|SWE-bench|Pour|Côté|Chez|Avec|Dans|Sur|Mais|Une?|L[ea]s?|Il|Elle|Ce|Cette|En|Au|Aux|Sous|Selon|[A-Z])$/;

/** Les noms de modèles entendus, chacun avec la phrase qui l'a nommé : elle seule est gardée, pas le briefing. */
export function nomsDeModeles(texte: string | null | undefined, max = 3): { nom: string; phrase: string }[] {
  const vus = new Map<string, string>();
  for (const phrase of (texte ?? "").split(/(?<=[.!?])\s+|\n+/)) {
    if (!/mod[èe]le|G ?G ?U ?F|param[èe]tres/i.test(phrase)) continue;
    for (const [nom] of phrase.matchAll(/[A-ZÉ][\w-]+(?: (?:[A-Z][\w-]*|\d[\w.]*))+/g)) {
      if (!nom.split(" ").some((m) => PAS_UN_MODELE.test(m)) && !vus.has(nom)) vus.set(nom, phrase.trim());
    }
  }
  return [...vus].slice(0, max).map(([nom, phrase]) => ({ nom, phrase }));
}
