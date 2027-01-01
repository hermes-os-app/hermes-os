"use client";

import { useEffect, useRef, useState } from "react";
import { nomRole } from "@/features/atelier/noms";
import { useSystemModelRoles } from "@/hooks/use-api";
import { useRolesAssignation } from "@/hooks/use-model-overrides";
import { nomModele } from "@/lib/noms";
import { lirePalette, type Commande } from "./chaine-logique";
import { Rebranchement } from "./rebranchement";

/** Commande rapide (touche « / ») : une phrase courte → une commande lue, montrée, et exécutée seulement après la
 *  confirmation. « mesurer » ne lance rien : il ouvre les bancs, où le formulaire garde ses garde-fous. */
export function Palette({ noeuds, onAller, onFermer }: {
  noeuds: { id: string; titre: string }[]; onAller: (id: string) => void; onFermer: () => void;
}) {
  const roles = useRolesAssignation();
  const flotte = useSystemModelRoles();
  const [texte, setTexte] = useState("");
  const champ = useRef<HTMLInputElement>(null);
  useEffect(() => { champ.current?.focus(); }, []);
  const reassignables = (roles.data?.roles ?? []).filter((r) => r.reassignable).map((r) => r.role);
  const modeles = (flotte.data?.models ?? []).map((m) => m.tag);
  const commande = lirePalette(texte, { roles: reassignables, modeles, noeuds: noeuds.map((n) => n.titre) });
  const [aConfirmer, setAConfirmer] = useState<Commande | null>(null);

  const executer = (c: Commande) => {
    if (c.genre === "aller") { onAller(noeuds.find((n) => n.titre === c.noeud)?.id ?? "modeles"); onFermer(); }
    else if (c.genre === "mesurer") { onAller("bancs"); onFermer(); }
    else setAConfirmer(c);
  };
  return (
    <div role="dialog" aria-label="Commande rapide" className="fixed left-1/2 top-24 z-50 w-[min(560px,92vw)] -translate-x-1/2 rounded-xl border border-hermes-border bg-hermes-card p-4 shadow-2xl">
      {aConfirmer && aConfirmer.genre !== "aller" && aConfirmer.genre !== "mesurer" ? (
        <Rebranchement role={aConfirmer.role} vers={aConfirmer.genre === "servir" ? aConfirmer.modele : null} onFin={onFermer} />
      ) : (
        <>
          <input ref={champ} value={texte} onChange={(e) => setTexte(e.target.value)} aria-label="Commande"
            onKeyDown={(e) => { if (e.key === "Enter" && commande) executer(commande); if (e.key === "Escape") onFermer(); }}
            placeholder="servir code avec mistral"
            className="min-h-10 w-full rounded-lg border border-hermes-border bg-[var(--hermes-bg-deep)] px-3 text-lu text-hermes-text outline-none focus:border-hermes-sodium" />
          <p className="mt-3 text-corps text-hermes-text" data-testid="lecture-palette">
            {!texte ? <span className="text-hermes-muted">Essaie « servir code avec mistral », « rétablir code », « mesurer mistral » ou « bancs ». Échap ferme.</span>
              : !commande ? <span className="text-hermes-muted">Je ne reconnais ni le rôle, ni le modèle, ni le tableau.</span>
              : commande.genre === "servir" ? <span title={`${commande.role} → ${commande.modele}`}>Servir <b>{nomRole(commande.role)}</b> avec <b>{nomModele(commande.modele)}</b>. Entrée, puis tu confirmes.</span>
              : commande.genre === "retablir" ? <span title={commande.role}>Rendre à <b>{nomRole(commande.role)}</b> son modèle par défaut. Entrée, puis tu confirmes.</span>
              : commande.genre === "mesurer" ? <span title={commande.modele}>Ouvrir les bancs pour mesurer <b>{nomModele(commande.modele)}</b>.</span>
              : <>Aller à <b>{commande.noeud}</b>.</>}
          </p>
        </>
      )}
    </div>
  );
}
