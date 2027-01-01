"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { factoryClient } from "@/services/client";
import type { DemandeReecriteFactory } from "@/services/client";
import { nomModele } from "@/lib/noms";
import { erreurTexte } from "./travail";

export interface DemandeChoisie { titre: string; demande: string; criteres: string[] }

/** « Préparer pour la Factory » : la description passe par un modèle avant de créer le travail, comme la consigne au Studio. Rien n'est
 *  remplacé sans un clic, et ce que le modèle a ajouté ou perdu se lit avant d'accepter. */
export function ReecrireLaDemande({ demande, titre, projet, onUtiliser }: { demande: string; titre: string; projet: string; onUtiliser: (d: DemandeChoisie) => void }) {
  const [proposition, setProposition] = useState<DemandeReecriteFactory | null>(null);
  const [texte, setTexte] = useState("");
  const [reponses, setReponses] = useState<Record<string, string>>({});
  const ecrire = useMutation({
    mutationFn: () => factoryClient.reecrireLaDemande({
      demande: demande.trim(), titre: titre.trim(), projet_id: projet,
      reponses: Object.entries(reponses).filter(([, r]) => r.trim()).map(([q, r]) => `${q} ${r.trim()}`).join("\n"),
    }),
    onSuccess: (p) => { setProposition(p.success ? p : null); setTexte(p.success ? p.demande : ""); },
  });
  const erreur = ecrire.data && !ecrire.data.success ? ecrire.data.error : ecrire.isError ? erreurTexte(ecrire.error) : "";
  const repondu = Object.values(reponses).some((r) => r.trim());
  const fermer = () => { setProposition(null); setReponses({}); };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Bouton petit disabled={!demande.trim() || ecrire.isPending} onClick={() => ecrire.mutate()}>
          {ecrire.isPending ? "Écriture…" : "Préparer pour la Factory"}
        </Bouton>
        <span className="text-petit text-hermes-muted">Un modèle précise ta demande. Tu relis avant de l&apos;utiliser.</span>
      </div>
      {erreur && <p role="alert" className="text-corps text-hermes-alarm">{erreur}</p>}
      {proposition && (
        <section aria-label="Demande proposée" className="space-y-4 border-l-2 border-hermes-gold bg-hermes-gold/5 px-4 py-3">
          <div>
            <h4 className="text-corps font-medium text-hermes-text-bright">{proposition.titre}</h4>
            <p className="text-petit text-hermes-muted">{proposition.nature} · {nomModele(proposition.modele)}</p>
          </div>
          <textarea aria-label="Texte proposé" rows={12} value={texte} onChange={(e) => setTexte(e.target.value)} className="b-champ w-full" />
          {proposition.oublies.length > 0 && (
            <p role="alert" className="text-corps text-hermes-amber">Dans ta demande, absent ici : {proposition.oublies.join(", ")}</p>
          )}
          <Liste titre="Ce que la Factory vérifiera" lignes={proposition.criteres} />
          <Liste titre="Ajouté par le modèle, à vérifier" lignes={proposition.suppositions} />
          {proposition.questions.length > 0 && (
            <div className="space-y-3">
              <h5 className="text-corps font-medium text-hermes-text">À toi de décider</h5>
              {proposition.questions.map((q) => (
                <div key={q.question} role="group" aria-label={q.question} className="space-y-1.5">
                  <p className="text-corps text-hermes-text">{q.question}</p>
                  <div className="flex flex-wrap items-center gap-2">
                    {q.reponses.map((r) => (
                      <button key={r} type="button" aria-pressed={reponses[q.question] === r} onClick={() => setReponses((x) => ({ ...x, [q.question]: x[q.question] === r ? "" : r }))}
                        className={`min-h-9 rounded border px-3 text-corps ${reponses[q.question] === r ? "border-hermes-gold text-hermes-text-bright" : "border-hermes-border text-hermes-muted hover:text-hermes-text"}`}>{r}</button>
                    ))}
                    <input aria-label={`Autre réponse : ${q.question}`} placeholder="Autre réponse" className="b-champ !h-9 min-w-40 flex-1"
                      value={q.reponses.includes(reponses[q.question] ?? "") ? "" : reponses[q.question] ?? ""} onChange={(e) => setReponses((x) => ({ ...x, [q.question]: e.target.value }))} />
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {repondu && <Bouton petit variante="p" disabled={ecrire.isPending} onClick={() => ecrire.mutate()}>Réécrire avec mes réponses</Bouton>}
            <Bouton petit variante={repondu ? undefined : "p"} disabled={!texte.trim()} onClick={() => { onUtiliser({ titre: proposition.titre, demande: texte.trim(), criteres: proposition.criteres }); fermer(); }}>Utiliser</Bouton>
            <Bouton petit onClick={fermer}>Garder la mienne</Bouton>
          </div>
        </section>
      )}
    </div>
  );
}

function Liste({ titre, lignes }: { titre: string; lignes: string[] }) {
  if (!lignes.length) return null;
  return (
    <div>
      <h5 className="text-corps font-medium text-hermes-text">{titre}</h5>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-corps text-hermes-muted">{lignes.map((l) => <li key={l}>{l}</li>)}</ul>
    </div>
  );
}
