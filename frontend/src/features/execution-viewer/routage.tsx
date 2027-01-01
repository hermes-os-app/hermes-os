"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/card";
import {
  executionsClient,
  systemClient,
  type PolitiqueRoutage,
  type StrategieRoutage,
} from "@/services/client";

export const LIBELLES_STRATEGIE: Record<StrategieRoutage, string> = {
  local_uniquement: "Local uniquement",
  local_d_abord: "Local d'abord",
  hybride: "Hybride",
  cloud_d_abord: "Cloud d'abord",
};

export const DESCRIPTIONS_STRATEGIE: Record<StrategieRoutage, string> = {
  local_uniquement: "jamais de cloud",
  local_d_abord: "le cloud seulement si aucun modèle local ne convient",
  hybride: "le cloud pour les types, la complexité ou le contexte choisis",
  cloud_d_abord: "le cloud pour toute tâche, s'il répond",
};

export interface ChoixRoutage {
  strategie: string;
  modele: string;
}

const CLE = ["executions", "routage"];

/** Le routage d'une exécution : stratégie et modèle, par défaut ceux de la
 *  politique. Les modèles proposés sont ceux que la machine sert vraiment
 *  (`/system/models`) et les modèles cloud gratuits ouverts maintenant. */
export function RoutageExecution({ valeur, onChange }: {
  valeur: ChoixRoutage;
  onChange: (c: ChoixRoutage) => void;
}) {
  const etat = useQuery({ queryKey: CLE, queryFn: executionsClient.routage, staleTime: 30_000 });
  const locaux = useQuery({ queryKey: ["system", "models"], queryFn: () => systemClient.models(), staleTime: 60_000 });
  const [reglages, setReglages] = useState(false);
  const e = etat.data;
  const champ = "w-full bg-hermes-elevated/60 border border-hermes-border px-2 py-1.5 text-petit text-hermes-text focus:outline-none";
  const tags = (locaux.data?.models ?? []).filter((m) => m.roles.length > 0).map((m) => m.tag);

  return (
    <div data-testid="routage-execution" className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        <label className="text-mini font-mono text-hermes-muted space-y-1">
          <span>Routage</span>
          <select aria-label="Stratégie de routage" className={champ} value={valeur.strategie}
            onChange={(ev) => onChange({ ...valeur, strategie: ev.target.value })}>
            <option value="">Politique ({e ? LIBELLES_STRATEGIE[e.politique.strategie] : "…"})</option>
            {(e?.strategies ?? []).map((s) => <option key={s} value={s}>{LIBELLES_STRATEGIE[s]}</option>)}
          </select>
        </label>
        <label className="text-mini font-mono text-hermes-muted space-y-1">
          <span>Modèle</span>
          <select aria-label="Modèle de l'exécution" className={champ} value={valeur.modele}
            onChange={(ev) => onChange({ ...valeur, modele: ev.target.value })}>
            <option value="">Automatique (routeur)</option>
            {tags.length > 0 && (
              <optgroup label="Local">
                {tags.map((t) => <option key={t} value={t}>{t}</option>)}
              </optgroup>
            )}
            {e?.cloud.ouvert && e.cloud.modeles.length > 0 && (
              <optgroup label="Cloud (accord Aegis à chaque envoi, quota et frais selon le fournisseur)">
                {e.cloud.modeles.map((m) => <option key={m.id} value={m.id}>{m.nom}</option>)}
              </optgroup>
            )}
          </select>
        </label>
      </div>
      {e && (
        <div className="flex flex-wrap items-center gap-2 text-mini font-mono text-hermes-muted">
          <span>{DESCRIPTIONS_STRATEGIE[(valeur.strategie || e.politique.strategie) as StrategieRoutage]}</span>
          <span>· cloud : {e.cloud.ouvert ? "ouvert (accord Aegis à chaque envoi)" : `fermé — ${e.cloud.raison}`}</span>
          <span>· repli local {e.politique.repli_local ? "permis" : "désactivé"}</span>
          <button type="button" className="ml-auto underline hover:text-hermes-text" aria-expanded={reglages}
            onClick={() => setReglages((v) => !v)}>
            Politique de routage
          </button>
        </div>
      )}
      {reglages && e && <ReglagesRoutage politique={e.politique} typesTache={e.types_tache} />}
    </div>
  );
}

/** La politique par défaut, réglable et persistée côté backend. Elle
 *  n'ouvre aucun fournisseur : clé, plafond et accord restent les portes. */
export function ReglagesRoutage({ politique, typesTache }: { politique: PolitiqueRoutage; typesTache: string[] }) {
  const qc = useQueryClient();
  const [p, setP] = useState(politique);
  useEffect(() => setP(politique), [politique]);
  const enregistrer = useMutation({
    mutationFn: executionsClient.reglerRoutage,
    onSuccess: () => qc.invalidateQueries({ queryKey: CLE }),
  });
  const reinitialiser = useMutation({
    mutationFn: executionsClient.reinitialiserRoutage,
    onSuccess: () => qc.invalidateQueries({ queryKey: CLE }),
  });
  const champ = "bg-hermes-elevated/60 border border-hermes-border px-2 py-1 text-petit text-hermes-text focus:outline-none";
  const basculerType = (t: string) =>
    setP((v) => ({ ...v, types_cloud: v.types_cloud.includes(t) ? v.types_cloud.filter((x) => x !== t) : [...v.types_cloud, t] }));
  return (
    <div data-testid="reglages-routage" className="space-y-2 border border-hermes-border/60 p-2 text-petit">
      <label className="flex items-center gap-2">
        <span className="w-40 text-hermes-muted">Stratégie par défaut</span>
        <select aria-label="Stratégie par défaut" className={champ} value={p.strategie}
          onChange={(ev) => setP({ ...p, strategie: ev.target.value as StrategieRoutage })}>
          {(Object.keys(LIBELLES_STRATEGIE) as StrategieRoutage[]).map((s) =>
            <option key={s} value={s}>{LIBELLES_STRATEGIE[s]}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={p.repli_local} onChange={(ev) => setP({ ...p, repli_local: ev.target.checked })} />
        <span>Reprendre en local si le cloud échoue (quota, refus, erreur)</span>
      </label>
      {p.strategie === "hybride" && (
        <div className="space-y-1">
          <div className="text-hermes-muted">Envoyer au cloud les tâches de type :</div>
          <div className="flex flex-wrap gap-2">
            {typesTache.map((t) => (
              <label key={t} className="flex items-center gap-1">
                <input type="checkbox" checked={p.types_cloud.includes(t)} onChange={() => basculerType(t)} /> {t}
              </label>
            ))}
          </div>
          <label className="flex items-center gap-2">
            <span className="w-40 text-hermes-muted">… ou de complexité ≥</span>
            <input aria-label="Complexité minimale" type="number" min={0} max={1} step={0.05} className={`${champ} w-20`}
              value={p.complexite_min} onChange={(ev) => setP({ ...p, complexite_min: Number(ev.target.value) })} />
          </label>
          <label className="flex items-center gap-2">
            <span className="w-40 text-hermes-muted">… ou contexte ≥ (jetons, 0 = non)</span>
            <input aria-label="Contexte minimal" type="number" min={0} step={1000} className={`${champ} w-28`}
              value={p.contexte_min} onChange={(ev) => setP({ ...p, contexte_min: Number(ev.target.value) })} />
          </label>
        </div>
      )}
      {enregistrer.error && <p className="text-hermes-alarm">{(enregistrer.error as Error).message}</p>}
      <div className="flex gap-2">
        <Button variant="primary" size="sm" disabled={enregistrer.isPending} onClick={() => enregistrer.mutate(p)}>
          {enregistrer.isSuccess && !enregistrer.isPending ? "Enregistré" : "Enregistrer"}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => reinitialiser.mutate()}>Défauts livrés</Button>
      </div>
    </div>
  );
}
