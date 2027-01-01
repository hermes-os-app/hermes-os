"use client";

import { FileMinus, FileOutput, FilePen, FilePlus } from "lucide-react";
import type { Livraison } from "@/services/conversation-stream";
import { pluriel } from "@/lib/noms";

export interface FichierDuFil { chemin: string; etat: "cree" | "modifie" | "supprime" | "deplace"; fois: number }

/** Un fichier rangé ailleurs à l'identique n'est ni créé ni supprimé : « 12 fichiers supprimés » faisait croire à une perte. */
export function parGeste(l: Livraison) {
  const partis = new Set(l.deplaces?.map(([ancien]) => ancien)), arrives = new Set(l.deplaces?.map(([, nouveau]) => nouveau));
  return {
    crees: l.crees.filter((c) => !arrives.has(c)), modifies: l.modifies,
    supprimes: l.supprimes.filter((c) => !partis.has(c)), deplaces: [...arrives],
  };
}

/** Ce que la conversation a fait aux fichiers, dans l'ordre du plus récent, une ligne par fichier. */
export function fichiersDuFil(livraisons: (Livraison | undefined)[]): FichierDuFil[] {
  const vus = new Map<string, FichierDuFil>();
  for (const l of livraisons) {
    if (!l) continue;
    const g = parGeste(l);
    for (const [ancien] of l.deplaces ?? []) vus.delete(ancien);
    for (const [etat, chemins] of [["cree", g.crees], ["modifie", g.modifies], ["supprime", g.supprimes], ["deplace", g.deplaces]] as const) {
      for (const chemin of chemins) {
        const avant = vus.get(chemin);
        vus.delete(chemin);
        // Créé puis modifié dans le même fil reste un fichier créé : c'est ce que l'opérateur y a gagné.
        vus.set(chemin, { chemin, etat: avant?.etat === "cree" && etat === "modifie" ? "cree" : etat, fois: (avant?.fois ?? 0) + 1 });
      }
    }
  }
  return [...vus.values()].reverse();
}

const ETATS = {
  cree: { icone: FilePlus, nom: "créé", ton: "text-hermes-green" },
  modifie: { icone: FilePen, nom: "modifié", ton: "text-hermes-amber" },
  deplace: { icone: FileOutput, nom: "déplacé", ton: "text-hermes-dim" },
  supprime: { icone: FileMinus, nom: "supprimé", ton: "text-hermes-red" },
};

/** Les fichiers de cette conversation (F1) : le site du 21/12, écrit dans un dossier caché, avait dû être cherché à la main. */
export function FichiersDuFil({ fichiers, onOuvrir }: { fichiers: FichierDuFil[]; onOuvrir: (chemin: string) => void }) {
  return (
    <ul>
      {fichiers.slice(0, 40).map((f) => {
        const { icone: Icone, nom, ton } = ETATS[f.etat];
        const fin = Math.max(f.chemin.lastIndexOf("/"), f.chemin.lastIndexOf("\\"));
        return (
          <li key={f.chemin}>
            <button type="button" disabled={f.etat === "supprime"} onClick={() => onOuvrir(f.chemin)} title={`${f.chemin}\n${nom}${f.fois > 1 ? `, ${pluriel(f.fois, "version")}` : ""}`}
              className="flex min-h-[32px] w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-hermes-text/[0.06] disabled:opacity-60">
              <Icone size={15} aria-hidden className={`shrink-0 ${ton}`} />
              <span className="shrink-0 truncate text-corps text-hermes-text-bright">{f.chemin.slice(fin + 1)}</span>
              <span className="min-w-0 flex-1 truncate text-petit text-hermes-dim">{fin > 0 ? f.chemin.slice(0, fin) : ""}</span>
              {f.fois > 1 && <span className="shrink-0 text-petit text-hermes-dim">{pluriel(f.fois, "version")}</span>}
              <span className="sr-only">{nom}</span>
            </button>
          </li>
        );
      })}
      {fichiers.length > 40 && <li className="px-1.5 text-petit text-hermes-dim">et {fichiers.length - 40} autres</li>}
    </ul>
  );
}
