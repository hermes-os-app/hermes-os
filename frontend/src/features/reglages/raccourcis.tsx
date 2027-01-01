import type { ReactNode } from "react";

type Touche = readonly [string, string];

/** Les touches qui marchent vraiment, lieu par lieu. Elles existaient toutes, dites nulle part : seul le hasard les faisait
 *  trouver (2026-12-26). Une touche ajoutée ailleurs s'ajoute ici. */
export const RACCOURCIS_CLAVIER: readonly { ou: string; touches: readonly Touche[] }[] = [
  { ou: "Partout", touches: [
    ["1 à 7", "Aller à un lieu"], [",", "Ouvrir les réglages"], ["b", "Replier la barre de gauche"],
    ["/ ou Ctrl K", "Chercher ou lancer une action"], ["?", "Expliquer ce que montre l'écran"],
  ] },
  { ou: "Dans une conversation", touches: [
    ["Entrée", "Envoyer"], ["Maj Entrée", "Aller à la ligne"], ["Échap", "Arrêter la réponse"],
    ["↑", "Reprendre ton dernier message"], ["Tab", "Prendre la suggestion"], ["Maj Tab", "Passer en mode plan"], ["/", "Voir les commandes"],
  ] },
  { ou: "Atelier et Arsenal", touches: [["f", "Voir tout le plan"], ["Ctrl molette", "Zoomer"]] },
  { ou: "Tri de la Mémoire", touches: [["g", "Garder"], ["p", "Plus tard"], ["e", "Écarter"]] },
  { ou: "Tri des rushes du Studio", touches: [["→", "Garder"], ["←", "Jeter"], ["↑", "Revenir au précédent"]] },
];

export function Raccourcis({ touches }: { touches: readonly Touche[] }): ReactNode {
  return (
    <dl className="reglages-touches">
      {touches.map(([touche, fait]) => (
        <div key={touche}><dt>{touche.split(" ").map((m, i) => (/^(à|ou)$/.test(m) ? <span key={i}> {m} </span> : <kbd key={i}>{m}</kbd>))}</dt><dd>{fait}</dd></div>
      ))}
    </dl>
  );
}
