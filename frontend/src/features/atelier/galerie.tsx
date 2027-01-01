"use client";

import type { ReactNode } from "react";

export interface Depart { id: string; nom: string; detail: string; titre: string; demande: string; dessin: ReactNode }

const trait = { fill: "none", stroke: "currentColor", strokeWidth: 1.5 } as const;

/** Quatre départs qui se complètent à la main. Les crochets marquent ce que l'opérateur doit remplir. */
export const DEPARTS: Depart[] = [
  { id: "site", nom: "Site vitrine", detail: "Présenter une activité, donner envie d'appeler.", titre: "Site vitrine",
    demande: "Un site d'une page pour [mon activité], à [ville].\n\nIl montre : ce que je propose, trois exemples ou photos, les tarifs, les horaires et comment me joindre.\nAmbiance : [sobre, chaleureuse…].\nLisible sur téléphone d'abord. Pages statiques, sans suivi des visiteurs.",
    dessin: <g {...trait}><rect x="6" y="6" width="108" height="60" rx="3" /><path d="M6 16h108M14 28h40M14 35h28" /><rect x="66" y="24" width="40" height="20" /><path d="M14 54h26M48 54h26M82 54h24" /></g> },
  { id: "outil", nom: "Outil interne", detail: "Une petite application avec une liste à tenir.", titre: "Outil interne",
    demande: "Une application web pour suivre [ce que je dois suivre].\n\nJe peux ajouter, modifier, archiver et chercher une fiche. Chaque fiche contient : [les champs].\nUne vue d'ensemble montre [ce qui presse].\nExport en CSV. Les données restent sur ma machine, dans une base SQLite.",
    dessin: <g {...trait}><rect x="6" y="6" width="108" height="60" rx="3" /><path d="M32 6v60M12 18h14M12 26h14M12 34h14M40 18h66M40 30h66M40 42h66M40 54h66M62 12v48" /></g> },
  { id: "script", nom: "Script", detail: "Une corvée faite d'une seule commande.", titre: "Script",
    demande: "Un script Python en ligne de commande qui [ce qu'il fait], à partir de [dossier ou fichier].\n\nIl montre d'abord ce qu'il va faire sans rien changer (option --essai), puis agit.\nIl n'efface jamais rien : il déplace ou copie.\nUn message clair en cas d'erreur, et des tests.",
    dessin: <g {...trait}><rect x="6" y="6" width="108" height="60" rx="3" /><path d="M16 22l8 6-8 6M30 34h24M16 46h52M16 55h36" /></g> },
  { id: "api", nom: "API", detail: "Un service que d'autres programmes appellent.", titre: "API",
    demande: "Une API HTTP qui permet de [ce qu'on doit pouvoir demander].\n\nRoutes voulues : [lire, créer, modifier…]. Réponses en JSON, erreurs expliquées, page /docs générée.\nUne route /sante pour vérifier qu'elle tourne. Données en SQLite, tests de chaque route.",
    dessin: <g {...trait}><circle cx="60" cy="36" r="12" /><rect x="8" y="10" width="24" height="14" /><rect x="8" y="48" width="24" height="14" /><rect x="88" y="29" width="24" height="14" /><path d="M32 17l18 12M32 55l18-12M72 36h16" /></g> },
];

/** Les départs, tant que la demande est vide : une page blanche est ce qui arrête le plus (proposition 38). */
export function GalerieDeDeparts({ onChoisir }: { onChoisir: (d: Depart) => void }) {
  return (
    <section aria-label="Départs possibles" className="space-y-2">
      <h3 className="text-corps text-hermes-muted">Partir d&apos;un modèle, ou écrire directement ta demande</h3>
      <ul className="grid grid-cols-1 gap-x-5 gap-y-3 sm:grid-cols-2 xl:grid-cols-4">
        {DEPARTS.map((d) => (
          <li key={d.id}>
            <button type="button" onClick={() => onChoisir(d)}
              className="flex w-full items-start gap-3 border-t border-hermes-border py-3 text-left text-hermes-muted hover:border-hermes-sodium hover:text-hermes-sodium focus-visible:text-hermes-sodium xl:flex-col">
              <svg viewBox="0 0 120 72" aria-hidden className="h-12 w-20 shrink-0 xl:h-[72px] xl:w-[120px]">{d.dessin}</svg>
              <span><span className="block text-lu text-hermes-text-bright">{d.nom}</span>
                <span className="block text-petit text-hermes-muted">{d.detail}</span></span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
