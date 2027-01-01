"use client";

import { nomModele, pluriel } from "@/lib/noms";

const RUNTIME: Record<string, string> = { "hermes-agent-acp": "Hermes Agent", direct: "réponse directe" };
/** Les outils de l'agent, nommés par ce qu'ils font. Un outil absent garde son nom : c'est encore une information. */
const OUTILS: Record<string, string> = {
  terminal: "commande", read_file: "lecture de fichier", write_file: "écriture de fichier", patch: "modification de fichier",
  search_files: "recherche dans les fichiers", skill_view: "compétence lue", web_search: "recherche web", web_extract: "page web lue",
  browser_exec: "navigateur", browser_navigate: "navigateur", delegate_task: "sous-agent", memory: "mémoire", todo: "plan", tool_describe: "outil consulté",
};

export function grouperOutils(outils: string[]): { nom: string; brut: string; fois: number; details: string[] }[] {
  const groupes = new Map<string, { nom: string; brut: string; fois: number; details: string[] }>();
  for (const o of outils) {
    const [brut, ...reste] = o.split(":");
    const cle = brut.trim();
    const g = groupes.get(cle) ?? { nom: OUTILS[cle] ?? cle.replace(/^mcp_+/, "").replace(/_+/g, " "), brut: cle, fois: 0, details: [] };
    g.fois += 1;
    if (reste.length) g.details.push(reste.join(":").trim());
    groupes.set(cle, g);
  }
  return [...groupes.values()].sort((a, b) => b.fois - a.fois);
}

/** Le modèle et les outils d'une réponse relue (F2) : une ligne, dépliable. Les commandes entières s'affichaient à la
 *  suite, douze lignes de texte brut sous une réponse de dix. */
export function CeQuiAServi({ model, runtime, outils = [], accords = [] }: {
  model?: string; runtime?: string; outils?: string[]; accords?: { action: string; cible: string; issue: string }[];
}) {
  const groupes = grouperOutils(outils);
  const resume = [model && nomModele(model), runtime && (RUNTIME[runtime] ?? "Hermes Agent"),
    outils.length ? pluriel(outils.length, "outil utilisé", "outils utilisés") : ""].filter(Boolean).join(" · ");
  if (!resume) return null;
  if (!groupes.length && !accords.length) return <p className="mt-2 text-petit text-hermes-dim" title={model}>{resume}</p>;
  return (
    <details className="mt-2 text-petit text-hermes-muted">
      <summary className="cursor-pointer text-hermes-dim hover:text-hermes-text" title={model}>{resume}</summary>
      <ul className="mt-1.5 space-y-1.5 border-l border-hermes-border pl-3">
        {groupes.map((g) => (
          <li key={g.brut}>
            <span className="text-hermes-text" title={g.brut}>{g.nom}{g.fois > 1 ? ` × ${g.fois}` : ""}</span>
            {g.details.slice(0, 6).map((d, i) => <span key={i} className="block truncate font-mono" title={d}>{d}</span>)}
            {g.details.length > 6 && <span className="block text-hermes-dim">et {g.details.length - 6} autres</span>}
          </li>
        ))}
        {accords.map((a, i) => <li key={`a${i}`}>Accord : {a.action || a.cible} ({a.issue === "approved" ? "donné" : a.issue === "refused" ? "refusé" : "sans réponse"})</li>)}
      </ul>
    </details>
  );
}
