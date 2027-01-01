"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { voiceClient, type EtatMoteur, type ReglageMoteurDTO } from "@/services/client";

const message = (e: unknown) => (e instanceof Error ? e.message : "échec");

/** Ce que chaque moteur expose, hors débit et hauteur : un curseur par réglage que **sa** bibliothèque applique.
 *  Les bornes, défauts et aides viennent du serveur (`/voice/reglages-moteurs`) : l'écran n'a pas de liste à tenir. */
export function ReglagesMoteur({ moteurs }: { moteurs: EtatMoteur[] }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["voice", "reglages-moteurs"], queryFn: voiceClient.reglagesMoteurs });
  const [choisi, setChoisi] = useState("pocket_tts");
  const [brouillon, setBrouillon] = useState<Record<string, number>>({});
  const specs: ReglageMoteurDTO[] = q.data?.schema[choisi] ?? [];
  const effectif = (cle: string) => brouillon[cle] ?? q.data?.valeurs[choisi]?.[cle] ?? 0;
  const apres = () => { setBrouillon({}); void qc.invalidateQueries({ queryKey: ["voice", "reglages-moteurs"] }); };
  const enregistrer = useMutation({
    mutationFn: () => voiceClient.enregistrerReglagesMoteur(choisi, brouillon), onSuccess: apres,
  });
  const reinitialiser = useMutation({
    mutationFn: () => voiceClient.reinitialiserReglagesMoteur(choisi), onSuccess: apres,
  });
  const noms: Record<string, string> = { pocket_tts: "Pocket TTS" };
  const ids = Object.keys(q.data?.schema ?? {});
  return (
    <Repli titre="Réglages fins de la voix" note="expressivité, fin de phrase">
      {q.isError && <p className="text-xs text-hermes-alarm">{message(q.error)}</p>}
      <div className="flex flex-col gap-4 text-corps">
        <label className="flex flex-col gap-1">
          <span className="text-hermes-dim">Moteur</span>
          <select aria-label="moteur à régler" className="b-champ w-full"
            value={choisi} onChange={(e) => { setChoisi(e.target.value); setBrouillon({}); }}>
            {ids.map((id) => {
              const etat = moteurs.find((m) => m.id === id);
              return <option key={id} value={id}>{noms[id] ?? id}{etat && etat.statut !== "disponible" && etat.statut !== "non_verifie" ? ` (${etat.statut.replaceAll("_", " ")})` : ""}</option>;
            })}
          </select>
        </label>
        {specs.map((s) => (
          <label key={s.cle} className="flex flex-col gap-1">
            <span className="flex justify-between text-hermes-text">
              {s.libelle}
              <span className="tabular-nums text-hermes-muted">
                {s.entier ? effectif(s.cle) : effectif(s.cle).toFixed(2)}
                <i className="ml-1 not-italic text-hermes-dim">(défaut {s.defaut})</i>
              </span>
            </span>
            <input type="range" aria-label={s.libelle} min={s.min} max={s.max} step={s.pas} value={effectif(s.cle)}
              onChange={(e) => setBrouillon({ ...brouillon, [s.cle]: Number(e.target.value) })}
              className="h-7 w-full accent-[var(--hermes-sodium)]" />
            <span className="text-petit text-hermes-dim">{s.aide}</span>
          </label>
        ))}
        <p className="text-petit text-hermes-dim">
          Le ton et l&apos;émotion viennent de la voix elle-même : crée-en une par description.
        </p>
        <div className="flex gap-2">
          <Bouton petit variante="p" disabled={Object.keys(brouillon).length === 0 || enregistrer.isPending}
            onClick={() => enregistrer.mutate()}>Enregistrer</Bouton>
          <Bouton petit disabled={reinitialiser.isPending} onClick={() => reinitialiser.mutate()}>Valeurs par défaut</Bouton>
        </div>
        {(enregistrer.isError || reinitialiser.isError) && (
          <p className="text-hermes-alarm">{message(enregistrer.error ?? reinitialiser.error)}</p>
        )}
      </div>
    </Repli>
  );
}
