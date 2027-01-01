"use client";

/** Réglages durables d'un modèle (ex-onglet Personnalisation, 2026-10-09) :
 *  alias, fenêtre de contexte, cache KV, réflexion et arguments bruts.
 *
 *  Chaque réglage vaut pour l'usage réel — assistant, missions, autonome —
 *  et se vérifie sur ce que le serveur sert (l'état affiché vient de la
 *  réponse, jamais d'un succès supposé). Un renommage est un alias
 *  d'affichage : le tag reste la clé des rôles, des bancs et des overrides.
 *  Il n'y a délibérément pas d'interrupteur « MTP » : une tête de
 *  décodage spéculatif dépend de ce que le GGUF porte, d'où l'échappatoire
 *  des arguments bruts. */
import { useState } from "react";
import { Bouton } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { useKvCapabilities, useSetKvOverride } from "@/hooks/use-kv-override";
import { useSetArgsOverride, useSetContextOverride, useSetModelLabel } from "@/hooks/use-model-overrides";
import { useSetReflexionModele } from "@/hooks/use-reflexion-modele";
import { nomModele } from "@/lib/noms";
import type { SystemModelDTO } from "@/services/client";

/** Hermes Agent tronque ses schémas d'outils sous ~64k servis et répond alors
 *  qu'il n'a pas d'outils (CLAUDE.md, « Contexte Ollama »). */
export const PLANCHER_AGENT = 65536;

const CHAMP_NU = "b-champ min-h-8 font-mono text-corps";

type ResultatOverride = { status: string; reload_triggered: boolean; reloaded: boolean; raison?: string };

export function StatutOverride({ result }: { result: ResultatOverride }) {
  if (result.status === "en_attente") {
    return (
      <p className="mt-1 text-corps text-hermes-gold">
        {result.raison ? `En attente : ${result.raison}` : "Pris en compte au prochain chargement"}
      </p>
    );
  }
  if (result.status === "applique" && result.reload_triggered) {
    return <p className="mt-1 text-corps text-[var(--ok)]">Rechargé</p>;
  }
  return <p className="mt-1 text-corps text-hermes-muted">Déjà appliqué</p>;
}

function Erreur({ e }: { e: unknown }) {
  return (
    <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">
      Échec : {e instanceof Error ? e.message : "erreur inconnue"}
    </p>
  );
}

function Bloc({ titre, children }: { titre: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-[var(--line)] py-3">
      <h4 className="text-corps font-medium text-hermes-text-bright">{titre}</h4>
      <div className="mt-2">{children}</div>
    </div>
  );
}

function Alias({ tag, label }: { tag: string; label: string | null }) {
  const [valeur, setValeur] = useState<string | null>(null);
  const setLabel = useSetModelLabel();
  const actuel = valeur ?? label ?? "";
  return (
    <Bloc titre="Nom affiché">
      <div className="flex items-center gap-2">
        <input
          aria-label="Nom affiché"
          value={actuel}
          onChange={(e) => setValeur(e.target.value)}
          placeholder={nomModele(tag)}
          className={`${CHAMP_NU} min-w-0 flex-1`}
        />
        <Bouton petit disabled={setLabel.isPending || actuel === (label ?? "")}
          onClick={() => setLabel.mutate({ tag, label: actuel.trim() || null })}>
          {setLabel.isPending ? "…" : "Appliquer"}
        </Bouton>
      </div>
      {setLabel.isError && <Erreur e={setLabel.error} />}
    </Bloc>
  );
}

function Contexte({ m }: { m: SystemModelDTO }) {
  const setContext = useSetContextOverride();
  const [valeur, setValeur] = useState<number | null>(null);
  const natif = m.context_native ?? m.context_max;
  const actuel = valeur ?? m.num_ctx_override ?? m.num_ctx_applied;
  return (
    <Bloc titre="Contexte">
      <p className="mb-2 text-petit text-hermes-muted">Combien de jetons il garde en tête. Au plus {natif.toLocaleString("fr-FR")}.</p>
      <div className="flex items-center gap-2">
        <input
          aria-label="Fenêtre de contexte"
          type="number" min={2048} max={natif} step={2048} value={actuel}
          onChange={(e) => setValeur(Number(e.target.value))}
          className={`${CHAMP_NU} w-28`}
        />
        <Bouton petit disabled={setContext.isPending || actuel === m.num_ctx_applied}
          onClick={() => setContext.mutate({ tag: m.tag, num_ctx: actuel })}>
          Appliquer
        </Bouton>
        {m.num_ctx_override != null && (
          <Bouton petit variante="f" disabled={setContext.isPending}
            onClick={() => { setValeur(null); setContext.mutate({ tag: m.tag, clear: true }); }}>
            Rétablir
          </Bouton>
        )}
      </div>
      {actuel > m.context_max && (
        <p className="mt-1 text-petit text-hermes-gold">
          C&apos;est plus que les {m.context_max.toLocaleString("fr-FR")} mesurés : si la carte ne suit pas, le chargement échouera et te le dira.
        </p>
      )}
      {(valeur ?? m.num_ctx_override) != null && actuel < PLANCHER_AGENT && (
        <p className="mt-1 text-petit text-hermes-gold">
          Sous 64 k, l&apos;agent des missions ne voit plus ses outils.
        </p>
      )}
      {setContext.data && <StatutOverride result={setContext.data} />}
      {setContext.isError && <Erreur e={setContext.error} />}
    </Bloc>
  );
}

function CacheKv({ m }: { m: SystemModelDTO }) {
  const [ouvert, setOuvert] = useState(false);
  const capacites = useKvCapabilities(ouvert ? m.tag : null);
  const setKv = useSetKvOverride();
  const [ctk, setCtk] = useState<string | null>(null);
  const [ctv, setCtv] = useState<string | null>(null);
  const data = capacites.data;
  const choixK = ctk ?? data?.ctk_applied ?? "";
  const choixV = ctv ?? data?.ctv_applied ?? "";
  const inchange = !!data && choixK === data.ctk_applied && choixV === data.ctv_applied;
  const r = setKv.data;
  return (
    <Bloc titre="Compression de la mémoire de travail (cache KV)">
      <div className="flex items-center gap-3">
        <span className="font-mono text-corps text-hermes-text">{m.kv_applied.ctk}/{m.kv_applied.ctv}</span>
        {!ouvert && <Bouton petit variante="f" onClick={() => setOuvert(true)}>Modifier</Bouton>}
      </div>
      {ouvert && (
        <div className="mt-2">
          {capacites.isPending && <p className="text-corps text-hermes-muted">Lecture des choix possibles…</p>}
          {capacites.isError && <Erreur e={capacites.error} />}
          {data && (
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1 font-mono text-petit text-hermes-muted">K
                <select value={choixK} onChange={(e) => setCtk(e.target.value)} className={CHAMP_NU}>
                  {data.ctk_options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </label>
              <label className="flex items-center gap-1 font-mono text-petit text-hermes-muted">V
                <select value={choixV} onChange={(e) => setCtv(e.target.value)} className={CHAMP_NU}>
                  {data.ctv_options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              </label>
              <Bouton petit disabled={inchange || setKv.isPending}
                onClick={() => setKv.mutate({ tag: m.tag, ctk: choixK, ctv: choixV })}>
                {setKv.isPending ? "Application…" : "Appliquer"}
              </Bouton>
              <Bouton petit variante="f" onClick={() => setOuvert(false)}>Fermer</Bouton>
            </div>
          )}
          {setKv.isError && <Erreur e={setKv.error} />}
          {r && r.status === "en_attente" && (
            <p className="mt-1 text-corps text-hermes-gold">
              Pris en compte au prochain chargement.
            </p>
          )}
          {r && r.reload_triggered && r.reloaded && (
            <p className="mt-1 text-corps text-[var(--ok)]">Appliqué, le modèle a été rechargé.</p>
          )}
          {r && r.reload_triggered && !r.reloaded && (
            <p className="mt-1 text-corps text-hermes-muted">C&apos;était déjà le réglage.</p>
          )}
        </div>
      )}
    </Bloc>
  );
}

const OPTIONS_REFLEXION: { valeur: boolean | null; label: string }[] = [
  { valeur: true, label: "Toujours" },
  { valeur: false, label: "Jamais" },
  { valeur: null, label: "Selon la tâche" },
];

/** Réflexion d'un modèle : un réglage par tag, donc commun à tous ses rôles. */
export function CommutateurReflexion({ tag, thinkingControl, reflexion }: {
  tag: string; thinkingControl: string; reflexion: boolean | null;
}) {
  const setReflexion = useSetReflexionModele();
  if (thinkingControl !== "switch") {
    return (
      <span className="text-corps text-hermes-muted">
        {thinkingControl === "model" ? "Il décide seul." : "Il ne sait pas réfléchir avant de répondre."}
      </span>
    );
  }
  return (
    <div className="b-seg" role="group" aria-label={`Réflexion de ${nomModele(tag)}`} title={tag}>
      {OPTIONS_REFLEXION.map((o) => {
        const on = reflexion === o.valeur;
        return (
          <button
            key={String(o.valeur)} type="button" aria-pressed={on}
            disabled={setReflexion.isPending}
            onClick={() => setReflexion.mutate({ tag, active: o.valeur })}
            className={on ? "on" : ""}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function Raisonnement({ m }: { m: SystemModelDTO }) {
  return (
    <Bloc titre="Réflexion avant de répondre">
      <CommutateurReflexion tag={m.tag} thinkingControl={m.thinking_control} reflexion={m.reflexion ?? null} />
    </Bloc>
  );
}

function ArgumentsBruts({ m }: { m: SystemModelDTO }) {
  const [ouvert, setOuvert] = useState(false);
  const [texte, setTexte] = useState<string | null>(null);
  const setArgs = useSetArgsOverride();
  const actuel = texte ?? (m.extra_args_override ?? m.extra_args_applied).join(" ");
  return (
    <Bloc titre="Arguments du moteur">
      {!ouvert ? (
        <div className="flex flex-wrap items-center gap-3">
          <code className="min-w-0 break-words text-petit text-hermes-muted">{m.extra_args_applied.length > 0 ? m.extra_args_applied.join(" ") : "aucun"}</code>
          <Bouton petit variante="f" aria-label="Modifier les arguments du moteur" onClick={() => setOuvert(true)}>Modifier</Bouton>
        </div>
      ) : (
        <>
          <textarea aria-label="Arguments du moteur" value={actuel} rows={2}
            onChange={(e) => setTexte(e.target.value)} className={`${CHAMP_NU} w-full`} />
          <p className="mt-1 text-petit leading-snug text-hermes-muted">
            Séparés par des espaces. Si le modèle ne comprend pas un argument, le chargement échoue et te le dit.
          </p>
          <div className="mt-2 flex items-center gap-2">
            <Bouton petit disabled={setArgs.isPending}
              onClick={() => setArgs.mutate({ tag: m.tag, extra_args: actuel.trim() === "" ? [] : actuel.trim().split(/\s+/) })}>
              Appliquer
            </Bouton>
            {m.extra_args_override != null && (
              <Bouton petit variante="f" disabled={setArgs.isPending}
                onClick={() => { setTexte(null); setArgs.mutate({ tag: m.tag, clear: true }); }}>
                Rétablir
              </Bouton>
            )}
            <Bouton petit variante="f" onClick={() => setOuvert(false)}>Fermer</Bouton>
          </div>
          {setArgs.data && <StatutOverride result={setArgs.data} />}
          {setArgs.isError && <Erreur e={setArgs.error} />}
        </>
      )}
    </Bloc>
  );
}

/** Tout ce qui se règle sur un modèle, dans la fiche, sous un repli. */
export function ReglagesModele({ m }: { m: SystemModelDTO }) {
  return (
    <Repli titre="Réglages avancés" note="nom, contexte, réflexion" testid="reglages-modele">
      <Alias key={`a-${m.tag}`} tag={m.tag} label={m.label} />
      <Contexte key={`c-${m.tag}`} m={m} />
      <Raisonnement m={m} />
      <CacheKv key={`k-${m.tag}`} m={m} />
      <ArgumentsBruts key={`g-${m.tag}`} m={m} />
    </Repli>
  );
}
