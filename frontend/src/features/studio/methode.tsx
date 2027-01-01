"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { studioClient, type RegleDTO } from "@/services/api/studio";
import { corriger, dire } from "./assistant";
import type { Fiche } from "./formulaire";

/** Les règles qui jugent le texte ; les autres tiennent aux réglages. */
const DU_TEXTE = new Set(["positif", "lexique", "citations", "visible", "camera", "etat_de_depart", "sections", "longueur", "qui_agit", "geste_unique", "poids_photo", "planche"]);

function Regle({ r, onCorriger, onDemander }: { r: RegleDTO; onCorriger: () => void; onDemander?: (t: string) => void }) {
  const c = r.correction;
  return (
    <li className="a-revoir">
      <Pt etat="a" />
      <div>
        <b>{r.titre}</b>
        {r.mots && <p className="text-hermes-gold">{r.mots}</p>}
        <p className="dit">{r.explication}</p>
        <small>Source : {r.source}</small>
        {c?.champ && <Bouton petit onClick={onCorriger}>{c.libelle}</Bouton>}
        {c?.demande && onDemander && <Bouton petit title="Ouvre l'assistant avec cette demande ; rien ne part sans toi" onClick={() => onDemander(c.demande!)}>{c.libelle}</Bouton>}
      </div>
    </li>
  );
}

/**
 * La méthode de l'opérateur, cochée toute seule sous la fiche, une demi-seconde après la dernière frappe (audit D2).
 *
 * Elle ne bloque jamais : « Rendre » reste actif avec dix règles ratées. Sous une proposition du réécrivain, c'est la
 * proposition qui est jugée.
 */
export function Methode({ workflow, consigne, parametres, references, projet, genre, h3, onCorriger, onDemander }: {
  workflow: string; consigne: string; parametres: Record<string, unknown>; references: number; projet: string; genre?: string; h3: boolean;
  onCorriger: (f: (x: Fiche) => Fiche) => void; onDemander?: (demande: string) => void;
}) {
  const demande = JSON.stringify({ gabarit: workflow, consigne, parametres, references, projet, ...(genre ? { genre } : {}) });
  const [posee, setPosee] = useState(demande);
  useEffect(() => { const t = setTimeout(() => setPosee(demande), 600); return () => clearTimeout(t); }, [demande]);
  const { data } = useQuery({
    queryKey: ["studio", "methode", posee], queryFn: () => studioClient.methode(JSON.parse(posee) as Parameters<typeof studioClient.methode>[0]), placeholderData: (x) => x, retry: false,
  });
  if (!data?.success) return null;
  const rates = data.regles.filter((r) => r.etat !== "ok"), tenues = data.regles.filter((r) => r.etat === "ok");
  const appris = data.appris;
  if (!data.regles.length && !appris?.reglages.length && !appris?.raisons.length) return null;
  return (
    <section className="st-methode" aria-label="Contrôle de la méthode">
      {data.regles.length > 0 && <h3>Méthode : {tenues.length} règle{tenues.length > 1 ? "s" : ""} sur {data.regles.length}</h3>}
      {h3 && consigne.trim() && !rates.some((r) => DU_TEXTE.has(r.id)) && <p className="text-hermes-arc">Consigne conforme à la méthode H3.</p>}
      {rates.length > 0 && <ul>{rates.map((r) => <Regle key={r.id} r={r} onDemander={onDemander} onCorriger={() => onCorriger((f) => corriger(f, r.correction!))} />)}</ul>}
      {rates.length > 0 && <p className="st-note">Des rappels : tu peux rendre quand même.</p>}
      {tenues.length > 0 && (
        <details><summary>{tenues.length} tenue{tenues.length > 1 ? "s" : ""}</summary>
          <ul>{tenues.map((r) => <li key={r.id}><Pt etat="o" /><div>{r.titre} <small>{r.source}</small></div></li>)}</ul></details>
      )}
      {appris && (appris.reglages.length > 0 || appris.raisons.length > 0) && (
        <details open={appris.reglages.length > 0}><summary>D&apos;après tes verdicts sur les {appris.libelle} : {appris.gardes} gardé{appris.gardes > 1 ? "s" : ""}, {appris.refuses} refusé{appris.refuses > 1 ? "s" : ""}</summary>
          <ul>
            {appris.reglages.map((x) => (
              <li key={x.nom}><div>{x.libelle} : <b>{dire(x.valeur)}</b>, gardé {x.gardes} fois{x.refuses ? `, refusé ${x.refuses}` : ""}{" "}
                <Bouton petit aria-label={`Reprendre ${x.libelle}`} onClick={() => onCorriger((f) => ({ ...f, parametres: { ...f.parametres, [x.nom]: x.valeur } }))}>Reprendre</Bouton></div></li>
            ))}
            {appris.raisons.map((x) => <li key={`${x.identifiant}-${x.note}`}><Pt etat={x.verdict === "refaire" ? "a" : "o"} /><div>{x.identifiant} : {x.note}</div></li>)}
          </ul></details>
      )}
    </section>
  );
}
