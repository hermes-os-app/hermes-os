/** Quel événement du bus rend quelle lecture périmée (2026-10-08).
 *
 *  Le Cockpit sondait chaque route à son rythme : une approbation déposée
 *  pendant une mission apparaissait jusqu'à quinze secondes plus tard, une
 *  mission terminée restait « en cours » jusqu'au sondage suivant. Le bus
 *  dit déjà quand quelque chose change ; il suffit de relire *ce* qui a
 *  changé. Les sondages restent, en filet, pour un bus coupé.
 *
 *  La table est par préfixe de sujet, pas par sujet : `backend/core/
 *  event_topics.py` en déclare plus de deux cents, et un sujet ajouté
 *  demain sous `mission.` doit invalider les missions sans qu'on y pense. */

export type CleRequete = readonly unknown[];

const EXECUTIONS: CleRequete[] = [["cockpit"], ["vue-executions"], ["missions"], ["executions"], ["execution", "statistics"]];

/** Ordre sans importance : un sujet peut correspondre à plusieurs règles. */
const REGLES: { prefixes: string[]; cles: CleRequete[] }[] = [
  { prefixes: ["mission.", "execution.", "planning.", "workflow."], cles: EXECUTIONS },
  { prefixes: ["task."], cles: [...EXECUTIONS, ["agents"]] },
  { prefixes: ["approval.", "validation.request", "security.validation."], cles: [["approbations-aegis"], ["cockpit"], ["vue-executions"]] },
  { prefixes: ["security.", "policy."], cles: [["security"]] },
  { prefixes: ["resource.", "vram.", "model.loaded", "model.unloaded", "model.switch_"], cles: [["runtime", "resources"], ["runtime", "loaded-models"], ["system", "models"]] },
  { prefixes: ["runtime."], cles: [["runtimes"], ["system", "health"]] },
  { prefixes: ["routing.", "model.decision."], cles: [["journal"]] },
  { prefixes: ["agent.created"], cles: [["agents"]] },
  { prefixes: ["workspace.", "project."], cles: [["workspace"], ["projects"]] },
];

/** Sujets qui ne disent jamais qu'une lecture a changé : jetons d'un tour
 *  de chat (des dizaines par seconde), mesures périodiques. */
const IGNORES = ["chat.token", "system.metrics", "stream."];

export function clesPourSujet(sujet: string): CleRequete[] {
  if (!sujet || IGNORES.some((p) => sujet.startsWith(p))) return [];
  const vues = new Map<string, CleRequete>();
  for (const r of REGLES) {
    if (r.prefixes.some((p) => sujet.startsWith(p))) {
      for (const c of r.cles) vues.set(JSON.stringify(c), c);
    }
  }
  return [...vues.values()];
}

/** Regroupe les invalidations : une rafale d'événements d'exécution (le
 *  journal en publie plusieurs par seconde) ne relit chaque clé qu'une fois
 *  par fenêtre. Front montant différé : la première invalidation part après
 *  `fenetreMs`, avec tout ce qui est arrivé entre-temps. */
export function creerRegroupeur(invalider: (cle: CleRequete) => void, fenetreMs = 1_000) {
  const enAttente = new Map<string, CleRequete>();
  let minuteur: ReturnType<typeof setTimeout> | null = null;
  const vider = () => {
    minuteur = null;
    const lot = [...enAttente.values()];
    enAttente.clear();
    for (const c of lot) invalider(c);
  };
  return {
    signaler(cles: CleRequete[]) {
      for (const c of cles) enAttente.set(JSON.stringify(c), c);
      if (enAttente.size && minuteur === null) minuteur = setTimeout(vider, fenetreMs);
    },
    arreter() {
      if (minuteur) clearTimeout(minuteur);
      minuteur = null;
      enAttente.clear();
    },
  };
}
