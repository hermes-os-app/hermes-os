"use client";

import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { Bouton } from "@/components/braise";
import { useSystemModelRoles } from "@/hooks/use-api";
import { nomModele } from "@/lib/noms";
import { estSpecialise } from "./model-picker";

/** Un tour qui n'a pas abouti, et de quoi repartir (A17). Le 21/12, deux modèles qui ne démarraient pas ont fait retaper
 *  la même demande deux fois : elle repart ici d'un clic, avec un autre modèle s'il le faut, sans se dédoubler. */
export function EchecDuTour({ erreur, modele, onReessayer }: { erreur: string; modele?: string; onReessayer?: (role?: string) => void }) {
  const [entier, setEntier] = useState(false);
  const { data } = useSystemModelRoles();
  const autres = (data?.models ?? []).filter((m) => m.tag !== modele && !estSpecialise(m.roles) && m.roles.length > 0)
    // Un modèle déjà chargé répond tout de suite : c'est le meilleur second essai.
    .sort((a, b) => Number(b.loaded) - Number(a.loaded));
  // La cause d'un serveur qui ne démarre pas est à la fin de son journal, pas au début du message.
  const lignes = erreur.trim().split("\n").filter((l) => l.trim());
  const long = erreur.length > 320 || lignes.length > 3;
  const court = long ? `${lignes[0].slice(0, 200)}\n${lignes.slice(-2).join("\n").slice(-300)}` : erreur;
  return (
    <div role="alert" className="mt-1.5 rounded-lg border border-hermes-red/40 bg-hermes-red/[0.08] px-3 py-3">
      <p className="text-corps font-medium text-hermes-red">La réponse n&apos;a pas abouti.</p>
      <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-petit text-hermes-text">{entier ? erreur : court}</pre>
      {long && <button type="button" onClick={() => setEntier((v) => !v)} className="mt-1 text-petit text-hermes-muted underline">{entier ? "Réduire" : "Voir le message entier"}</button>}
      {onReessayer && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Bouton petit variante="p" onClick={() => onReessayer()}><RefreshCw size={14} aria-hidden /> Réessayer</Bouton>
          {autres.length > 0 && (
            <select aria-label="Réessayer avec un autre modèle" value="" onChange={(e) => e.target.value && onReessayer(e.target.value)} className="conv-filtre">
              <option value="">Réessayer avec un autre modèle…</option>
              {autres.map((m) => <option key={m.tag} value={m.tag}>{m.label ?? nomModele(m.tag)}{m.loaded ? " (déjà chargé)" : ""}</option>)}
            </select>
          )}
        </div>
      )}
    </div>
  );
}
