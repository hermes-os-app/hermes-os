"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { majClient, type VuePublication } from "@/services/client";
import { messageErreur } from "./mises-a-jour";

/** Envoyer une version aux autres PC. N'apparaît que chez l'auteur : le backend dit `peut_publier`, et sans la clé qui signe, ni ce
 *  bouton ni son adresse n'existent (backend/maj/publication.py). */
const CLE = ["maj", "publication"];

export function PublierUneVersion() {
  const qc = useQueryClient();
  const [confirmer, setConfirmer] = useState(false);
  const { data: v, isError, error } = useQuery({
    queryKey: CLE,
    queryFn: majClient.publication,
    refetchInterval: (q) => ((q.state.data as VuePublication | undefined)?.suivi?.statut === "en_cours" ? 3_000 : false),
  });
  const publier = useMutation({
    mutationFn: majClient.publier,
    onSuccess: (d) => { setConfirmer(false); qc.setQueryData(CLE, d); },
  });
  const enCours = v?.suivi?.statut === "en_cours";
  const etape = v?.suivi?.journal.at(-1)?.message;

  return (
    <section className="mt-8 border-t border-[var(--line)] pt-4" aria-label="Publier une version" data-testid="publier-version">
      <h3 className="text-lu font-medium text-hermes-text-bright">Publier pour les autres PC</h3>
      <p className="mt-1 text-corps text-hermes-muted">Toi seul vois cette partie. Les autres copies n&apos;acceptent que les versions signées par ce PC, et viennent les chercher ici : il doit être allumé.</p>
      {isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(error)}</p>}
      {v && (
        <>
          <p className="mt-3 text-corps text-hermes-text">
            {v.derniere ? <>Dernière version publiée : {v.derniere.version}, le {new Date(v.derniere.publiee_le * 1000).toLocaleDateString("fr-FR")}.</> : "Aucune version publiée pour l'instant."}
          </p>
          {v.refus ? <p className="mt-2 text-corps text-hermes-muted">Pas maintenant : {v.refus}.</p> : (
            <>
              <p className="mt-3 text-corps text-hermes-text">Dans la version {v.prochaine} :</p>
              <ul translate="no" className="mt-1 list-disc pl-5 text-corps text-hermes-muted">{v.nouveautes.map((n) => <li key={n}>{n}</li>)}</ul>
            </>
          )}
          {!v.refus && !confirmer && (
            <div className="mt-3"><Bouton onClick={() => setConfirmer(true)} disabled={enCours}>{enCours ? "Publication en cours…" : `Publier la version ${v.prochaine}`}</Bouton></div>
          )}
          {confirmer && (
            <div className="mt-3" role="dialog" aria-label="Confirmer la publication">
              <p className="text-corps text-hermes-text">La version sera proposée à tous les PC qui ont Hermes OS. Une fois installée chez eux, elle ne se reprend pas : une erreur se corrige par la version suivante.</p>
              <p className="mt-1 text-corps text-hermes-muted">Avant de partir, la version passe tous les tests et chaque écran est ouvert comme sur un PC neuf. Au premier défaut, rien n&apos;est publié. Compte environ 8 minutes.</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Bouton variante="p" onClick={() => publier.mutate()} disabled={publier.isPending}>{publier.isPending ? "Lancement…" : "Publier"}</Bouton>
                <Bouton variante="f" onClick={() => setConfirmer(false)}>Annuler</Bouton>
              </div>
            </div>
          )}
          {publier.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(publier.error)}</p>}
          {v.suivi && (
            <p role="status" className={`mt-2 text-corps ${v.suivi.statut === "echec" ? "text-[var(--alarm)]" : v.suivi.statut === "reussi" ? "text-[var(--ok)]" : "text-hermes-text"}`}>
              {enCours ? `${etape ?? "Préparation"}…` : v.suivi.statut === "echec" ? `Échec : ${v.suivi.message}` : v.suivi.message}
            </p>
          )}
        </>
      )}
    </section>
  );
}
