"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useBancReponse, useBancReponses } from "@/hooks/use-banc";
import { nomModele } from "@/lib/noms";
import { nombre } from "./banc-logique";

/** Ce que les modèles ont répondu, énoncé compris. Cinq des huit défauts de mesure de l'ancien banc venaient du juge : une note se
 *  vérifie ici, sur la réponse brute. */

const FIN: Record<string, string> = { coupee: "réponse coupée", trop_long: "trop long", tours: "n'a jamais conclu" };

export function BancReponses({ modeles, competences, noms }: { modeles: string[]; competences: string[]; noms: Record<string, string> }) {
  const [modele, setModele] = useState(modeles[0] ?? "");
  const [competence, setCompetence] = useState(competences[0]);
  if (!modeles.length) return <p className="text-corps">Aucune réponse : rien n&apos;est encore mesuré pour ce rôle.</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <select aria-label="Modèle" value={modele} onChange={(e) => setModele(e.target.value)} className="b-champ !text-corps">
          {modeles.map((m) => <option key={m} value={m}>{nomModele(m)}</option>)}
        </select>
        <select aria-label="Compétence" value={competence} onChange={(e) => setCompetence(e.target.value)} className="b-champ !text-corps">
          {competences.map((c) => <option key={c} value={c}>{noms[c]}</option>)}
        </select>
      </div>
      <Liste key={`${modele}/${competence}`} modele={modele} competence={competence} />
    </div>
  );
}

function Liste({ modele, competence }: { modele: string; competence: string }) {
  const q = useBancReponses(modele, competence);
  const [ouverte, setOuverte] = useState("");
  if (q.isError) return <p role="alert" className="text-corps">Les réponses ne se lisent pas pour le moment.</p>;
  if (!q.data) return <p className="text-corps">Lecture…</p>;
  if (!q.data.reponses.length) return <p className="text-corps">Pas encore de réponse pour cette compétence.</p>;
  return (
    <ul className="space-y-2">
      {q.data.reponses.map((r) => {
        const cle = `${r.reglage}/${r.epreuve}`;
        return (
          <li key={cle}>
            <Bouton petit variante="f" aria-expanded={ouverte === cle} onClick={() => setOuverte(ouverte === cle ? "" : cle)}>
              Niveau {r.niveau} : {r.reussi ? "réussie" : `ratée${FIN[r.fin] ? `, ${FIN[r.fin]}` : ""}`} · {nombre(r.duree_s, 0)} s
            </Bouton>
            {ouverte === cle ? <Reponse reglage={r.reglage} epreuve={r.epreuve} /> : null}
          </li>
        );
      })}
    </ul>
  );
}

function Reponse({ reglage, epreuve }: { reglage: string; epreuve: string }) {
  const q = useBancReponse(reglage, epreuve);
  if (q.isError) return <p role="alert" className="text-corps">Cette réponse ne se lit pas pour le moment.</p>;
  if (!q.data) return <p className="text-corps">Lecture…</p>;
  const bloc = "b-champ max-h-80 overflow-auto whitespace-pre-wrap break-words !text-corps";
  return (
    <div className="space-y-2 pt-2">
      {q.data.raison ? <p className="text-corps">{q.data.raison}</p> : null}
      <p className="text-corps"><b>Énoncé</b></p>
      <div className={bloc} tabIndex={0} role="region" aria-label="Énoncé">{q.data.enonce}</div>
      {/* eslint-disable-next-line @next/next/no-img-element -- image engendrée, servie en data: */}
      {q.data.image ? <img src={q.data.image} alt="Image de l'épreuve" className="max-w-full" /> : null}
      <p className="text-corps"><b>Réponse</b></p>
      <div className={bloc} tabIndex={0} role="region" aria-label="Réponse">{q.data.texte || "(vide)"}</div>
    </div>
  );
}
