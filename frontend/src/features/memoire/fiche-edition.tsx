"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Etiquette } from "@/components/braise";
import { useMemoryCycle } from "@/hooks/use-api";
import { memoryClient } from "@/services/client";
import type { MemoryModification } from "@/types/hermes";

const PREFIXE = "memory:long:";

/** Identifiant de la mémoire épisodique derrière un nœud du graphe, ou `null`
 *  (notes de coffre, mémoire de l'agent : lecture seule, Hermes n'y écrit pas). */
export const idSouvenir = (idNoeud: string): string | null =>
  idNoeud.startsWith(PREFIXE) ? idNoeud.slice(PREFIXE.length) : null;

/** Édition encadrée d'un souvenir, dans la fiche de la galaxie (refonte Mémoire, étape 1).
 *  Remplace les `window.prompt` : Corriger montre l'ancienne et la nouvelle valeur avant
 *  d'écrire ; « Périmer » ne supprime rien (l'entrée reste, restaurable) ; l'oubli définitif
 *  est un geste à part, replié et confirmé. */
export function FicheEdition({ idNoeud, projet, onChoisir }: { idNoeud: string; projet: string | null; onChoisir?: (id: string) => void }) {
  const id = idSouvenir(idNoeud);
  const cycle = useMemoryCycle();
  const liste = useQuery({ queryKey: ["memory", "list"], queryFn: memoryClient.list, enabled: !!id });
  const pourquoi = useQuery({ queryKey: ["memory", "pourquoi", id], queryFn: () => memoryClient.pourquoi(id!), enabled: !!id });
  const [mode, setMode] = useState<"corriger" | "verifier" | "oubli" | null>(null);
  const [texte, setTexte] = useState("");
  const [par, setPar] = useState("");
  const [apercu, setApercu] = useState<MemoryModification | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  if (!id) {
    return <p className="mt-4 text-petit text-hermes-dim">Lecture seule : Hermes n&apos;écrit pas dans cette source.</p>;
  }
  const entree = liste.data?.find((e) => e.id === id);
  if (liste.isLoading) return <p className="mt-4 text-petit text-hermes-muted">Lecture du souvenir…</p>;
  if (!entree) return <p className="mt-4 text-petit text-hermes-dim">Souvenir introuvable dans l&apos;index.</p>;

  const proj = entree.project_id ?? projet;
  const active = !entree.etat || entree.etat === "actif";
  const fermer = () => { setMode(null); setApercu(null); setErreur(null); };
  const agir = (action: () => Promise<unknown>) => {
    setErreur(null);
    cycle.mutate(action, {
      onSuccess: fermer,
      onError: (e) => setErreur(e instanceof Error ? e.message : "Action refusée"),
    });
  };
  const voirApercu = async () => {
    setErreur(null);
    try { setApercu(await memoryClient.modifier(id, texte, true, proj)); }
    catch (e) { setErreur(e instanceof Error ? e.message : "Aperçu refusé"); }
  };

  return (
    <div className="mt-5 border-t border-[var(--line)] pt-3 text-petit">
      <Etiquette>Mémoire · {active ? "active" : entree.etat}</Etiquette>
      <p translate="no" className="mt-2 whitespace-pre-wrap break-words text-hermes-text">{entree.content}</p>
      <p className="b-mono mt-1 text-mini text-hermes-dim">
        {entree.origine ?? "origine inconnue"} · {entree.verifie_le ? `vérifiée le ${entree.verifie_le.slice(0, 10)}` : "jamais vérifiée"}
      </p>

      {pourquoi.data && (
        <div className="mt-3 border-l border-[var(--line)] pl-2.5">
          <Etiquette>Pourquoi l&apos;agent s&apos;en souvient</Etiquette>
          {pourquoi.data.servie === 0
            ? <p className="mt-1 text-hermes-dim">Jamais servie à l&apos;agent depuis le début de la trace.</p>
            : <>
                <p className="mt-1 text-hermes-text">Servie {pourquoi.data.servie} fois, dernière le {pourquoi.data.derniere?.slice(0, 10)}.</p>
                <p className="b-mono mt-1 text-mini text-hermes-dim">demandes : {[...new Set(pourquoi.data.requetes.map((r) => r.requete))].slice(0, 3).join(" · ")}</p>
                {pourquoi.data.avec.length > 0 && onChoisir && (
                  <div className="mt-1.5"><span className="b-mono text-mini text-hermes-dim">souvent servie avec</span>
                    {pourquoi.data.avec.slice(0, 4).map((v) => (
                      <button key={v.id} type="button" onClick={() => onChoisir(PREFIXE + v.id)}
                        className="block text-left text-hermes-muted hover:text-[var(--ember)]">{liste.data?.find((e) => e.id === v.id)?.content.slice(0, 60) ?? v.id} · {v.fois}×</button>
                    ))}
                  </div>
                )}
              </>}
        </div>
      )}

      {mode === null && (
        <div className="mt-3 flex flex-wrap gap-2">
          {active && <Bouton petit onClick={() => { setTexte(entree.content); setMode("corriger"); }}>Corriger</Bouton>}
          {active && !entree.en_quarantaine && <Bouton petit onClick={() => setMode("verifier")}>Vérifier</Bouton>}
          {entree.etat !== "historique" && (
            <Bouton petit disabled={cycle.isPending}
              onClick={() => agir(() => memoryClient.etat(id, active ? "obsolete" : "actif", proj))}>
              {active ? "Périmer" : "Restaurer"}
            </Bouton>
          )}
          <button type="button" className="b-etiquette !text-mini hover:!text-[var(--alarm)]" onClick={() => setMode("oubli")}>
            Oubli définitif…
          </button>
        </div>
      )}

      {mode === "corriger" && (
        <div className="mt-3">
          <textarea aria-label="Nouvelle valeur du souvenir" value={texte} rows={4}
            onChange={(e) => { setTexte(e.target.value); setApercu(null); }}
            className="w-full rounded border border-[var(--line)] bg-transparent p-2 text-petit text-hermes-text-bright" />
          {apercu && (
            <div className="mt-2 space-y-1 border-l-2 border-[var(--ember)] pl-2">
              <p translate="no" className="text-hermes-dim line-through">{apercu.ancienne.content}</p>
              <p translate="no" className="text-hermes-text-bright">{apercu.nouvelle.content}</p>
              <p className="text-mini text-hermes-dim">L&apos;ancienne valeur reste en historique.</p>
            </div>
          )}
          <div className="mt-2 flex gap-2">
            {!apercu
              ? <Bouton petit variante="p" disabled={!texte.trim() || texte.trim() === entree.content.trim()} onClick={() => void voirApercu()}>Voir le changement</Bouton>
              : <Bouton petit variante="p" disabled={cycle.isPending} onClick={() => agir(() => memoryClient.modifier(id, texte, false, proj))}>Confirmer</Bouton>}
            <Bouton petit onClick={fermer}>Annuler</Bouton>
          </div>
        </div>
      )}

      {mode === "verifier" && (
        <div className="mt-3">
          <input aria-label="Qui confirme" placeholder="Qui confirme que c'est toujours vrai ?" value={par}
            onChange={(e) => setPar(e.target.value)}
            className="w-full rounded border border-[var(--line)] bg-transparent p-2 text-petit text-hermes-text-bright" />
          <div className="mt-2 flex gap-2">
            <Bouton petit variante="p" disabled={!par.trim() || cycle.isPending} onClick={() => agir(() => memoryClient.verifier(id, par.trim(), proj))}>Confirmer</Bouton>
            <Bouton petit onClick={fermer}>Annuler</Bouton>
          </div>
        </div>
      )}

      {mode === "oubli" && (
        <div className="mt-3 border border-[var(--alarm)] p-2">
          <p className="text-hermes-text">Oublier ce souvenir et toutes ses versions ? Irréversible : seule une trace sans contenu reste dans l&apos;audit. Préfère « Périmer ».</p>
          <div className="mt-2 flex gap-2">
            <Bouton petit disabled={cycle.isPending} onClick={() => agir(() => memoryClient.oublier(id, proj))}>Oublier définitivement</Bouton>
            <Bouton petit onClick={fermer}>Annuler</Bouton>
          </div>
        </div>
      )}
      {erreur && <p role="alert" className="b-mono mt-2 text-mini text-[var(--alarm)]">{erreur}</p>}
    </div>
  );
}
