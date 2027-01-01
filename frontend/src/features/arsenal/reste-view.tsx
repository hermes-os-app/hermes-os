"use client";

import { Bouton } from "@/components/braise";
import { useAgents } from "@/hooks/use-api";
import { AgentsView } from "./agents-view";
import { CapacitesView } from "./capacites-view";
import { EvolutionView } from "./evolution-view";
import nuees from "./nuee-modeles.module.css";
import { StockageView } from "./stockage-view";
import { ChaineNoeud } from "./vue-ensemble";

export type Piece = "stockage" | "evolution" | "capacites" | "agents" | "chaine";

export const PIECES: Record<Piece, { titre: string; dit: string }> = {
  stockage: { titre: "Stockage", dit: "Ce qui prend la place sur le disque, et ce que tu peux déplacer ou supprimer." },
  evolution: { titre: "Ce que Hermes a appris", dit: "Ce qui échoue, ce qu'il propose d'automatiser et ce qu'il améliore seul la nuit." },
  capacites: { titre: "Capacités", dit: "Ce que l'agent sait faire, et ce que ça lui coûte à lire." },
  agents: { titre: "Agents", dit: "Qui travaille, et avec quel modèle." },
  chaine: { titre: "Rejouer un autre jour", dit: "Quel modèle a répondu ce jour-là, et les essais en parallèle." },
};

/** Le reste de l'Arsenal : chaque partie garde ses fonctions et s'ouvre seule, à la place des neuf tableaux du canevas. */
export function ResteView({ piece, onOuvrir, onPalette }: { piece: Piece | null; onOuvrir: (p: Piece | null) => void; onPalette: () => void }) {
  const agents = useAgents();
  if (piece) {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Bouton petit variante="f" onClick={() => onOuvrir(null)}>← Le reste</Bouton>
          <h2 className="text-titre font-semibold text-hermes-text-bright">{PIECES[piece].titre}</h2>
        </div>
        <div className={nuees.carte}>
          {piece === "stockage" ? <StockageView /> : piece === "evolution" ? <EvolutionView /> : piece === "capacites" ? <CapacitesView />
            : piece === "agents" ? <AgentsView /> : <ChaineNoeud onPalette={onPalette} />}
        </div>
      </div>
    );
  }
  return (
    <div className={nuees.cartes}>
      {(Object.keys(PIECES) as Piece[]).map((p) => (
        <section key={p} className={`${nuees.carte} flex flex-col items-start gap-3`} aria-label={PIECES[p].titre}>
          <h2 className="text-titre font-semibold text-hermes-text-bright">{PIECES[p].titre}{p === "agents" && agents.data ? <small className={`ml-2 font-mono text-petit ${nuees.fort}`}>{agents.data.length}</small> : null}</h2>
          <p className="flex-1 text-corps text-hermes-text">{PIECES[p].dit}</p>
          <Bouton petit aria-label={`Ouvrir ${PIECES[p].titre}`} onClick={() => onOuvrir(p)}>Ouvrir</Bouton>
        </section>
      ))}
    </div>
  );
}
