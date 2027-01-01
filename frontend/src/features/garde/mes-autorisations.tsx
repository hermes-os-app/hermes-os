"use client";

/** Garde › Sécurité › Mes autorisations (2026-12-24) : ce que l'opérateur a accordé pour durer, et de quoi le reprendre.
 *  Une règle ne s'écrit que par lui : ici, ou par « Toujours autoriser » sur une carte du chat. */
import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useAutorisations, useGesteAutorisation } from "@/hooks/use-autorisations";
import { securityClient, type CopieDTO, type ReglePermanenteDTO, type SuggestionDTO } from "@/services/api/securite";
import { pluriel } from "@/lib/noms";
import { CLASSE_CHAMP, Chargement, Erreur, Puce, messageErreur, quand } from "./garde-ui";

const nomDe = (chemin: string) => chemin.split(/[\\/]/).filter(Boolean).pop() ?? chemin;

function Ligne({ titre, detail, info, children }: { titre: React.ReactNode; detail?: string; info?: string; children?: React.ReactNode }) {
  return (
    <li className="flex min-h-[48px] flex-wrap items-center gap-x-3 gap-y-1 border-t border-[var(--line)] py-2">
      <span className="min-w-0 flex-1 basis-[220px]">
        <span className="block break-words text-corps text-hermes-text-bright">{titre}</span>
        {detail ? <span className="block truncate text-petit text-hermes-muted" title={detail}>{detail}</span> : null}
      </span>
      {info ? <span className="text-petit text-hermes-muted">{info}</span> : null}
      {children}
    </li>
  );
}

const Rubrique = ({ titre, vide, children }: { titre: string; vide?: string; children?: React.ReactNode }) => (
  <div className="mt-5">
    <h4 className="mb-1.5 text-corps font-semibold text-hermes-text-bright">{titre}</h4>
    {vide ? <p className="text-corps text-hermes-muted">{vide}</p> : <ul>{children}</ul>}
  </div>
);

export function Modification({ copie, onAnnuler, occupe }: { copie: CopieDTO; onAnnuler: (id: string) => void; occupe: boolean }) {
  return (
    <Ligne titre={nomDe(copie.chemin)} detail={copie.chemin} info={`${copie.existait ? "modifié" : "créé"} ${quand(copie.le)}`}>
      {copie.annulee ? <Puce>annulé</Puce> : (
        <Bouton petit variante="f" disabled={occupe} onClick={() => onAnnuler(copie.id)}
          title={copie.existait ? "Remettre le fichier comme il était juste avant" : "Retirer ce fichier, qui n'existait pas"}>Annuler</Bouton>
      )}
    </Ligne>
  );
}

export function MesAutorisations() {
  const { data, isLoading, error } = useAutorisations();
  const retirerRegle = useGesteAutorisation(securityClient.retirerRegle);
  const accorder = useGesteAutorisation((s: SuggestionDTO) => securityClient.ajouterRegle(s.commande, s.projet));
  const etendre = useGesteAutorisation((r: ReglePermanenteDTO) => securityClient.ajouterRegle(r.modele.replace(/ …$/, ""), r.projet, true));
  const fermer = useGesteAutorisation(securityClient.fermerDossier);
  const ouvrir = useGesteAutorisation((chemin: string) => securityClient.ouvrirDossier(chemin, true));
  const annuler = useGesteAutorisation(securityClient.annulerModification);
  const [chemin, setChemin] = useState("");
  const rate = [retirerRegle, accorder, etendre, fermer, ouvrir, annuler].find((m) => m.error)?.error;

  if (isLoading) return <Chargement quoi="Lecture de tes autorisations" />;
  if (!data) return <Erreur quoi="Autorisations illisibles" erreur={error} />;
  const ecriture = data.dossiers.filter((d) => d.ecriture);

  return (
    <div>
      <p className="text-corps text-hermes-muted">Ce qui passe sans te demander. Une commande sensible (sudo, suppression en bloc, envoi vers Git) te demande toujours, quelle que soit la règle.</p>
      {rate ? <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(rate)}</p> : null}

      {data.suggestions.length > 0 && (
        <Rubrique titre="Tu les acceptes à chaque fois">
          {data.suggestions.map((s) => (
            <Ligne key={s.projet + s.modele} titre={<code>{s.modele}</code>} detail={nomDe(s.projet)} info={`acceptée ${s.fois} fois ce mois-ci`}>
              <Bouton petit disabled={accorder.isPending} onClick={() => accorder.mutate(s)}>Toujours autoriser</Bouton>
            </Ligne>
          ))}
        </Rubrique>
      )}

      <Rubrique titre="Commandes" vide={data.regles.length ? undefined : "Aucune règle. « Toujours autoriser », sur une carte du chat, en crée une."}>
        {data.regles.map((r) => (
          <Ligne key={r.id} titre={<code>{r.modele}</code>} detail={r.projet ? `Dans ${nomDe(r.projet)}` : "Dans tous les projets"}
            info={r.utilisations ? `${pluriel(r.utilisations, "passage")}, ${quand(r.derniere_utilisation)}` : "jamais servie"}>
            {r.projet ? (
              <Bouton petit variante="f" disabled={etendre.isPending} title="Dans tous les projets, plus seulement celui-ci"
                onClick={() => etendre.mutate(r)}>Partout</Bouton>
            ) : null}
            <Bouton petit variante="f" disabled={retirerRegle.isPending} onClick={() => retirerRegle.mutate(r.id)}>Retirer</Bouton>
          </Ligne>
        ))}
      </Rubrique>

      <Rubrique titre="Dossiers que l'assistant peut modifier" vide={ecriture.length ? undefined : "Aucun, en dehors du projet lié à la conversation."}>
        {ecriture.map((d) => (
          <Ligne key={d.chemin} titre={d.nom} detail={d.chemin}>
            <Bouton petit variante="f" disabled={fermer.isPending} onClick={() => fermer.mutate(d.chemin)}>Fermer</Bouton>
          </Ligne>
        ))}
      </Rubrique>
      <form className="mt-2.5 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (chemin.trim()) ouvrir.mutate(chemin.trim(), { onSuccess: () => setChemin("") }); }}>
        <input value={chemin} onChange={(e) => setChemin(e.target.value)} spellCheck={false} placeholder="Chemin complet du dossier" aria-label="Dossier à ouvrir en écriture"
          className={`${CLASSE_CHAMP} min-w-[180px] flex-1`} />
        <Bouton type="submit" disabled={!chemin.trim() || ouvrir.isPending}>Ouvrir en écriture</Bouton>
      </form>

      <Rubrique titre="Dernières modifications" vide={data.modifications.length ? undefined : "Rien à annuler."}>
        {data.modifications.slice(0, 12).map((c) => <Modification key={c.id} copie={c} occupe={annuler.isPending} onAnnuler={annuler.mutate} />)}
      </Rubrique>
    </div>
  );
}
