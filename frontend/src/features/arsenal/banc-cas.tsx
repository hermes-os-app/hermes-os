"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useBancAjouterCas, useBancRetirerCas } from "@/hooks/use-banc";
import type { BancCasDTO } from "@/services/client";

/** Une question à laquelle un modèle a mal répondu devient une épreuve : la question, ce que la réponse doit dire, ce qu'elle ne doit
 *  pas dire. Rien n'est ramassé tout seul, et tout reste sur cette machine. */

const lignes = (t: string) => t.split("\n").map((l) => l.trim()).filter(Boolean);

export function BancCas({ cas }: { cas: BancCasDTO[] }) {
  const [question, setQuestion] = useState("");
  const [attendus, setAttendus] = useState("");
  const [interdits, setInterdits] = useState("");
  const ajouter = useBancAjouterCas();
  const retirer = useBancRetirerCas();
  const pret = question.trim() !== "" && lignes(attendus).length + lignes(interdits).length > 0;
  const envoyer = () => ajouter.mutate({ question: question.trim(), attendus: lignes(attendus), interdits: lignes(interdits) },
    { onSuccess: () => { setQuestion(""); setAttendus(""); setInterdits(""); } });
  return (
    <div className="space-y-4">
      <p className="text-corps">Une réponse ratée du chat ou de l&apos;Atelier ? Fais-en une épreuve : chaque modèle mesuré ensuite y répondra. N&apos;y mets rien de ton employeur.</p>
      <label className="block space-y-1"><span className="text-corps">La question posée</span>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} className="b-champ w-full !text-corps" /></label>
      <label className="block space-y-1"><span className="text-corps">La réponse doit contenir (un texte par ligne)</span>
        <textarea value={attendus} onChange={(e) => setAttendus(e.target.value)} rows={2} className="b-champ w-full !text-corps" /></label>
      <label className="block space-y-1"><span className="text-corps">Elle ne doit pas contenir (un texte par ligne)</span>
        <textarea value={interdits} onChange={(e) => setInterdits(e.target.value)} rows={2} className="b-champ w-full !text-corps" /></label>
      <Bouton variante="p" disabled={!pret || ajouter.isPending} onClick={envoyer}>Ajouter l&apos;épreuve</Bouton>
      {ajouter.isError ? <p role="alert" className="text-corps">Pas ajoutée. Vérifie la question et réessaie.</p> : null}
      <ul className="space-y-2">
        {cas.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3">
            <span className="text-corps">{c.question.length > 120 ? `${c.question.slice(0, 120)}…` : c.question}</span>
            <Bouton petit variante="f" disabled={retirer.isPending} aria-label={`Retirer l'épreuve « ${c.question.slice(0, 40)} »`} onClick={() => retirer.mutate(c.id)}>Retirer</Bouton>
          </li>
        ))}
      </ul>
    </div>
  );
}
