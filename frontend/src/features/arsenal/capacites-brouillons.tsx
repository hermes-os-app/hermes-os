"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { ilYA } from "@/lib/temps";
import { skillsClient, type BrouillonSkill, type BrouillonsSkills } from "@/services/api/skills";
import { messageErreur, Volet } from "./capacites-pieces";

export const CLE_BROUILLONS = ["skills", "brouillons"];

function Brouillon({ b }: { b: BrouillonSkill }) {
  const qc = useQueryClient();
  const poser = { onSuccess: (d: BrouillonsSkills) => { qc.setQueryData(CLE_BROUILLONS, d); qc.invalidateQueries({ queryKey: ["approbations-aegis"] }); } };
  const corriger = useMutation({ mutationFn: skillsClient.corriger, ...poser });
  const installer = useMutation({ mutationFn: skillsClient.installerBrouillon, ...poser });
  const retirer = useMutation({ mutationFn: skillsClient.retirerBrouillon, ...poser });
  const [texte, setTexte] = useState(b.texte);
  const change = texte.trim() !== b.texte.trim();
  const r = installer.data?.resultat;
  const erreur = corriger.error ?? installer.error ?? retirer.error;
  return (
    <Repli titre={b.titre} note={b.installe ? `donnée à l'agent : ${b.installe}` : b.defauts.length ? "à compléter" : `brouillon, ${ilYA(b.le)}`} testid="brouillon">
      <div className="space-y-3">
        <p className="max-w-prose text-corps text-hermes-muted">Écrit par {b.modele} depuis {b.genre === "travail" ? "un travail de l'Atelier" : "une conversation"}. Relis et corrige : l&apos;agent suivra ce texte à la lettre.</p>
        <label className="block text-petit text-hermes-muted">Mode d&apos;emploi
          <textarea className="b-champ mt-1 w-full !text-corps" rows={18} value={texte} onChange={(e) => setTexte(e.target.value)} /></label>
        {b.defauts.map((d) => <p key={d} className="text-corps text-hermes-alarm">À corriger : {d}.</p>)}
        <div className="flex flex-wrap gap-2">
          {change ? <Bouton petit variante="p" disabled={corriger.isPending} onClick={() => corriger.mutate({ id: b.id, texte })}>Enregistrer mes corrections</Bouton>
            : <Bouton petit variante="p" disabled={installer.isPending || b.defauts.length > 0} onClick={() => installer.mutate(b.id)}>{b.installe ? "Mettre à jour chez l'agent" : "Donner à l'agent"}</Bouton>}
          <Bouton petit variante="f" disabled={retirer.isPending} onClick={() => { if (window.confirm(`Jeter le brouillon « ${b.titre} » ?`)) retirer.mutate(b.id); }}>Jeter ce brouillon</Bouton>
        </div>
        {r ? <p role="status" className="text-corps text-hermes-text">{r.statut === "posee" ? `L'agent connaît maintenant « ${r.skill} ». Mesure-la avec « Une compétence aide-t-elle vraiment ? », puis signe-la.`
          : r.statut === "approbation_requise" ? "Ton accord est nécessaire : rien n'a été écrit. Donne-le dans la Garde, puis refais le geste." : `Refusé : ${r.raison ?? "sans raison donnée"}`}</p> : null}
        {erreur ? <p role="alert" className="text-corps text-hermes-alarm">{messageErreur(erreur)}</p> : null}
      </div>
    </Repli>
  );
}

/** Une réussite devient une compétence (audit F6) : le modèle rédige, l'opérateur relit, Aegis demande, l'agent reçoit. */
export function Brouillons() {
  const requete = useQuery({ queryKey: CLE_BROUILLONS, queryFn: skillsClient.brouillons, retry: false });
  const l = requete.data?.brouillons ?? [];
  return (
    <Volet requete={requete} vide={l.length ? null : "Aucun brouillon. Dans le Dialogue, ouvre une conversation qui a bien marché, puis « Autres actions », « En faire une compétence »."}>
      <div>{l.map((b) => <Brouillon key={`${b.id}:${b.texte.length}`} b={b} />)}</div>
    </Volet>
  );
}

/** Le geste, là où la réussite est sous les yeux : le menu d'une conversation, la fiche d'un travail. */
export function useEnFaireUneCompetence() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: skillsClient.rediger, onSuccess: (d: BrouillonsSkills) => qc.setQueryData(CLE_BROUILLONS, d) });
}
