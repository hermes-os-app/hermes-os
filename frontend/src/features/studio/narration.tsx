"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Loader2, Plus, Trash2 } from "lucide-react";
import { Card } from "@/components/ui/card";
import { useStudioNarrate } from "@/hooks/use-api";
import { studioClient, type NarrationDTO } from "@/services/api/studio";

/**
 * Le formulaire de narration du Studio Center (HOS-196).
 *
 * ## Pourquoi il existe
 *
 * La narration (HOS-195 ; voix locale depuis le 2026-11-14) n'était joignable que par l'agent, via
 * l'outil MCP `studio_narrate` — aucun écran, aucune route REST. Pour
 * narrer une réplique, il fallait donc décrire dans le chat ce qu'on
 * voulait entendre plutôt que de le taper directement, ce que ce Center
 * fait déjà pour le rendu d'image (voir `composer.tsx`).
 *
 * ## Ce qu'il ne fait pas
 *
 * Il ne propose pas les voix du chat : depuis le 2026-12-17, le Studio ne lit
 * qu'avec Drama 3, seule voix qui joue un texte. Le jeu s'écrit entre crochets
 * dans la réplique, il n'y a donc pas de réglage à côté.
 */

interface Replique {
  id: string;
  texte: string;
}

function nouvelleReplique(n: number): Replique {
  return { id: `replique_${n}`, texte: "" };
}

export function Narration({ initiales, onNarre }: {
  /** Le texte de chaque plan, une réplique par plan (écran de montage, 2026-12-16). */
  initiales?: Replique[];
  onNarre?: (r: NarrationDTO, lignes: Replique[]) => void;
} = {}) {
  const [repliques, setRepliques] = useState<Replique[]>(initiales?.length ? initiales : [nouvelleReplique(1)]);
  const [dossier, setDossier] = useState("");
  const [voix, setVoix] = useState("");
  const { data: choix } = useQuery({ queryKey: ["studio", "voix"], queryFn: studioClient.voix, staleTime: 60000 });
  const narrer = useStudioNarrate();
  // Sans Drama 3, ce sont les voix du chat qui lisent, sur le processeur (2026-12-28).
  const duPc = (choix?.defaut ?? "").startsWith("pocket/");

  const ajouter = () =>
    setRepliques((r) => [...r, nouvelleReplique(r.length + 1)]);

  const retirer = (id: string) =>
    setRepliques((r) => (r.length > 1 ? r.filter((x) => x.id !== id) : r));

  const modifier = (id: string, champ: "id" | "texte", valeur: string) =>
    setRepliques((r) => r.map((x) => (x.id === id ? { ...x, [champ]: valeur } : x)));

  const soumettre = () => {
    const lignes = repliques
      .filter((r) => r.texte.trim())
      .map((r) => ({ id: r.id.trim() || r.id, texte: r.texte }));
    if (!lignes.length) return;
    narrer.mutate({ lignes, dossier: dossier.trim() || undefined, voix: voix || undefined }, { onSuccess: (r) => { if (r.success) onNarre?.(r, lignes); } });
  };

  const reponse = narrer.data;
  const pretes = repliques.some((r) => r.texte.trim());

  return (
    <Card
      title="Narration"
      subtitle={duPc ? "Les voix de Hermes, sur le processeur" : "Drama 3, sur la carte"}
      accent="amber"
    >
      <div className="flex flex-col gap-3">
        <p className="text-corps leading-relaxed text-hermes-muted">
          {duPc ? "Un fichier son par réplique, prêt en quelques secondes, même pendant un rendu. Ces voix lisent le texte sans le jouer : ce qui est entre crochets n'est pas dit."
            : "Un fichier WAV par réplique, la meilleure de trois prises. Le jeu s'écrit entre crochets, il n'est pas lu : « [émue, à voix basse] Il est revenu. » La voix prend toute la carte : elle attend la fin d'un rendu."}
        </p>

        <div className="flex flex-col gap-2">
          {repliques.map((r, i) => (
            <div key={i} className="flex items-start gap-2">
              <input
                type="text"
                value={r.id}
                onChange={(e) => modifier(r.id, "id", e.target.value)}
                placeholder={`replique_${i + 1}`}
                title="Identifiant — nomme le fichier de sortie"
                className="border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50 w-28 shrink-0"
              />
              <textarea
                value={r.texte}
                onChange={(e) => modifier(r.id, "texte", e.target.value)}
                placeholder="Ce que la voix doit dire…"
                rows={2}
                className="border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50 flex-1"
              />
              <button
                onClick={() => retirer(r.id)}
                disabled={repliques.length === 1}
                title="Retirer cette réplique"
                className="mt-1.5 shrink-0 rounded-lg border border-hermes-border p-1.5
                  text-hermes-muted transition-all hover:border-hermes-alarm/40
                  hover:text-hermes-alarm disabled:opacity-30"
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}

          <button
            onClick={ajouter}
            className="flex w-fit items-center gap-1.5 rounded-lg border border-hermes-border/50
              px-3 py-1.5 font-mono text-corps text-hermes-muted transition-all
              hover:border-hermes-amber/40 hover:text-hermes-gold"
          >
            <Plus size={11} /> Ajouter une réplique
          </button>
        </div>

        <label className="flex flex-col gap-1">
          <span className="tech-label">Voix</span>
          <select value={voix || choix?.defaut || ""} onChange={(e) => setVoix(e.target.value)}
            className="border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none focus:border-hermes-sodium">
            {(choix?.voix ?? []).map((v) => <option key={v.id} value={v.id}>{v.nom}{v.langue === "fr" ? "" : ` (${v.langue})`}</option>)}
          </select>
        </label>

        <label className="flex flex-col gap-1">
          <span className="tech-label">Dossier de sortie (optionnel)</span>
          <input
            type="text"
            value={dossier}
            onChange={(e) => setDossier(e.target.value)}
            placeholder="horodaté sous les générations si vide"
            className="border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50"
          />
        </label>

        <div className="flex items-center justify-between gap-3">
          <div className="min-h-[18px] flex-1">
            {reponse && !reponse.success && (
              <div className="flex items-start gap-1.5">
                <AlertTriangle size={12} className="mt-0.5 shrink-0 text-hermes-alarm" />
                <span className="text-corps leading-relaxed text-hermes-alarm">
                  {reponse.error || reponse.erreur || "la synthèse a échoué"}
                </span>
              </div>
            )}
            {reponse?.success && (
              <span className="num text-corps text-hermes-arc">
                {reponse.segments.length} réplique(s) synthétisée(s) — {reponse.dossier}
              </span>
            )}
            {narrer.isError && (
              <span className="text-corps text-hermes-alarm">
                {(narrer.error as Error).message}
              </span>
            )}
          </div>

          <button
            onClick={soumettre}
            disabled={!pretes || narrer.isPending}
            className="b-bouton p"
          >
            {narrer.isPending && <Loader2 size={12} className="animate-spin" />}
            {narrer.isPending ? "Synthèse…" : "Narrer"}
          </button>
        </div>

        {/* Le détail par réplique : `reussie` globale masque une réplique
            en échec au milieu d'un lot qui a autrement fonctionné — le
            même défaut que "success: true" au-dessus d'un travail
            partiel, contre lequel ce dépôt écrit des tests depuis
            HOS-190. */}
        {reponse && reponse.segments.length > 0 && (
          <div className="flex flex-col gap-1 border-t border-hermes-border/40 pt-2.5">
            {reponse.segments.map((s) => (
              <div key={s.id} className="flex flex-wrap items-start gap-1.5">
                {s.reussi ? (
                  <CheckCircle2 size={12} className="mt-0.5 shrink-0 text-hermes-arc" />
                ) : (
                  <AlertTriangle size={12} className="mt-0.5 shrink-0 text-hermes-alarm" />
                )}
                <span className="num text-corps text-hermes-muted">{s.id}</span>
                {s.reussi ? (
                  <span className="text-corps text-hermes-dim">
                    {s.duree_s ? `${s.duree_s.toFixed(1)} s` : ""} — {s.chemin.split(/[\\/]/).pop()}
                  </span>
                ) : (
                  <span className="text-corps text-hermes-alarm">{s.erreur}</span>
                )}
                {s.reussi && <audio src={studioClient.fichierUrl(s.chemin)} controls preload="none" className="h-8 w-full" />}
                {s.prises && s.prises.length > 0 && (
                  <details className="w-full text-petit text-hermes-muted">
                    <summary className="cursor-pointer">{s.prises.length} prises</summary>
                    {s.prises.map((p) => (
                      <p key={p.sortie} className={p.retenue ? "text-hermes-text" : ""}>
                        graine {p.graine} · {p.duree_s.toFixed(1)} s · {p.debit?.toFixed(1)} syll/s · {p.juste ? "juste" : "écart"}{p.coupee ? " · coupée après le texte" : ""}{p.retenue ? " · retenue" : ""} : « {p.entendu} »
                      </p>
                    ))}
                  </details>
                )}
              </div>
            ))}
            {reponse.complete && (
              <span className="text-corps text-hermes-gold">
                Pour le montage : {reponse.complete.split(/[\\/]/).slice(-2).join("/")} (toutes les répliques)
              </span>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

export default Narration;
