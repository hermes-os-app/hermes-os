"use client";

import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { useStudioCalibration, useStudioCalibrer, useStudioState, useStudioVram } from "@/hooks/use-api";
import { studioClient, type WorkflowDTO } from "@/services/api/studio";
import { formatGio } from "@/lib/format";
import { Erreur, Nombre } from "./champs";
import { imagesH3 } from "./formulaire";

function Ligne({ l, v }: { l: string; v: ReactNode }) {
  return <div className="flex justify-between gap-4"><dt className="text-hermes-dim">{l}</dt><dd className="text-right text-hermes-text">{v}</dd></div>;
}

/** Après une coupure, le modèle reste parfois chargé : redémarrer ComfyUI rend la carte (L'opérateur, 2026-12-16). */
function RedemarrerComfyUI() {
  const qc = useQueryClient();
  const r = useMutation({
    mutationFn: (forcer: boolean) => studioClient.redemarrerComfyUI(forcer),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["studio"] }),
  });
  const aConfirmer = r.data?.raison === "rendu_en_cours" && !r.isPending;
  return (
    <div className="space-y-1.5 border-t border-hermes-border pt-2.5 text-corps">
      {aConfirmer ? (
        <p className="flex flex-wrap items-center gap-2 text-hermes-alarm">Un rendu tourne : {r.data?.error}
          <Bouton petit variante="a" onClick={() => r.mutate(true)}>Redémarrer quand même</Bouton>
          <Bouton petit onClick={() => r.reset()}>Laisser tourner</Bouton></p>
      ) : <Bouton petit title="Décharge les modèles restés sur la carte" disabled={r.isPending} onClick={() => r.mutate(false)}>{r.isPending ? "Redémarrage… (~25 s)" : "Redémarrer ComfyUI"}</Bouton>}
      <Erreur texte={aConfirmer ? undefined : r.data && !r.data.success ? r.data.error : r.error?.message} />
      {r.data?.success && <p className="b-mono text-corps text-hermes-arc">Redémarré · carte occupée : {formatGio(r.data.vram_avant)} → {formatGio(r.data.vram_apres)} Gio</p>}
    </div>
  );
}

/* ── La carte : ComfyUI et sa mémoire ───────────────────────────────────── */

function CarteNoeud({ demarrer }: { demarrer: { mutate: () => void; isPending: boolean; error: Error | null } }) {
  const { data: etat } = useStudioState();
  // Le backend suit encore le rendu alors que la file de ComfyUI est vide : un serveur
  // redémarré, que le suivi ne déclare perdu qu'au deuxième relevé. « Prêt » mentirait.
  const actif = (etat?.file.en_cours ?? 0) > 0 || etat?.dernier_rendu?.etat === "en_cours";
  const { data: vram } = useStudioVram(actif);
  if (!etat) return <p className="b-mono text-corps text-hermes-dim">Relevé de ComfyUI…</p>;
  // Un rendu échoué ne doit pas laisser le panneau sur « Prêt » (défaut du 2026-11-15).
  const echec = !actif && etat.dernier_rendu?.etat === "echec";
  return (
    <div className="space-y-3">
      <p className="flex items-center gap-2.5">
        <Pt etat={etat.joignable && !echec ? (actif ? "v" : "o") : undefined} />
        <b className="text-lu font-medium text-hermes-text-bright">{echec ? "Échec du rendu" : etat.joignable ? (actif ? "Rendu en cours" : "Prêt") : "ComfyUI arrêté"}</b>
      </p>
      {echec && <Erreur texte={etat.dernier_rendu?.erreur || "le rendu a échoué sans message"} />}
      {!etat.joignable && (
        <>
          <p className="text-corps leading-relaxed text-hermes-muted">Hermes OS ne le lance jamais de lui-même. Un rendu attend son tour tant qu&apos;une mission, la voix ou la Factory tient la carte.</p>
          <Bouton variante="p" disabled={demarrer.isPending} onClick={() => demarrer.mutate()}>{demarrer.isPending ? "Démarrage…" : "Démarrer ComfyUI"}</Bouton>
          <Erreur texte={demarrer.error?.message} />
        </>
      )}
      {etat.joignable && (
        <dl className="space-y-1 b-mono text-corps">
          <Ligne l="file de ComfyUI" v={`${etat.file.en_cours} en cours · ${etat.file.en_attente} en attente`} />
          <Ligne l="version" v={etat.version || "non mesurée"} />
          <Ligne l="VRAM du processus" v={vram?.mesure && vram.octets ? `${formatGio(vram.octets)} Gio` : (vram?.raison ?? "non mesurée")} />
          {/* Zéro veut dire « non mesuré », jamais « carte pleine ». */}
          <Ligne l="VRAM libre" v={etat.vram_libre ? `${formatGio(etat.vram_libre)} / ${formatGio(etat.vram_totale)} Gio` : "non mesurée"} />
        </dl>
      )}
      {/* Aussi quand il ne répond pas : figé, il passe pour arrêté, et « Démarrer » n'y change rien. */}
      <RedemarrerComfyUI />
    </div>
  );
}

/* ── Calibration : la plus grande tuile que la carte décode ─────────────── */

function CalibrationNoeud({ onUtiliser }: { onUtiliser?: (tuile: number) => void }) {
  const { data } = useStudioCalibration();
  const mesurer = useStudioCalibrer();
  const [largeur, setLargeur] = useState<number | "">(544);
  const [hauteur, setHauteur] = useState<number | "">(960);
  const [secondes, setSecondes] = useState<number | "">(5.04);
  const mesures = Object.entries(data?.mesures ?? {}).filter(([k]) => k.startsWith("h3:"));
  return (
    <div className="space-y-3">
      <p className="text-corps leading-relaxed text-hermes-muted">Décode un plan vide à cette taille pour trouver la plus grande tuile qui tient : moins de raccords dans l&apos;image. Quelques minutes, carte libre.</p>
      <div className="flex flex-wrap items-end gap-3 text-corps text-hermes-muted">
        <span className="space-y-1"><span className="block">Largeur</span><Nombre libelle="Largeur à mesurer" valeur={largeur} p={{ mini: 256, maxi: 2048, genre: "entier" }} className="w-20" onChange={setLargeur} /></span>
        <span className="space-y-1"><span className="block">Hauteur</span><Nombre libelle="Hauteur à mesurer" valeur={hauteur} p={{ mini: 256, maxi: 2048, genre: "entier" }} className="w-20" onChange={setHauteur} /></span>
        <span className="space-y-1"><span className="block">Durée (s)</span><Nombre libelle="Durée à mesurer" valeur={secondes} p={{ mini: 1, maxi: 15, genre: "decimal" }} className="w-20" onChange={setSecondes} /></span>
        <Bouton disabled={!largeur || !hauteur || !secondes || mesurer.isPending}
          onClick={() => mesurer.mutate({ largeur: Number(largeur), hauteur: Number(hauteur), images: imagesH3(Number(secondes)), refaire: true })}>
          {mesurer.isPending ? "Mesure…" : "Mesurer"}
        </Bouton>
      </div>
      <Erreur texte={mesurer.data && !mesurer.data.success ? mesurer.data.error : mesurer.error?.message} />
      {mesures.length === 0 && <p className="text-corps text-hermes-muted">Rien de mesuré pour H3 : les rendus gardent la tuile de 512, qui tient.</p>}
      <ul className="space-y-1">
        {mesures.map(([k, m]) => (
          <li key={k} className="flex items-center justify-between gap-2 b-mono text-corps text-hermes-text">
            <span>{k.slice(3).replace(/x(\d+)$/, " · $1 images")} : tuile {m.tuile}{m.mesure_le ? ` (${m.mesure_le})` : ""}</span>
            {onUtiliser && <Bouton petit title="Pour la vidéo ouverte dans la fiche" onClick={() => onUtiliser(m.tuile)}>Utiliser</Bouton>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ── Graphe : l'éditeur de ComfyUI ─────────────────────────────────────── */

function GrapheNoeud({ workflows }: { workflows: Record<string, WorkflowDTO> }) {
  return (
    <div className="space-y-2 text-corps text-hermes-muted">
      <p>Pour changer le graphe lui-même : ouvre <span className="b-mono text-hermes-text">hermes/&lt;nom&gt;.api.json</span> dans ComfyUI, modifie, réexporte au même nom (format API).</p>
      <ul className="b-mono text-corps">
        {Object.entries(workflows).map(([n, w]) => (
          <li key={n} className="flex items-center gap-2"><Pt etat={w.pret === false ? "a" : w.pret ? "o" : undefined} />{n}<span className="text-hermes-dim">· {Object.keys(w.parametres).length} réglages</span></li>
        ))}
      </ul>
      <a className="b-bouton s inline-block" href="/comfy/" target="_blank" rel="noreferrer">Ouvrir ComfyUI</a>
    </div>
  );
}

/** Le tiroir « Carte » : ce que fait la carte graphique, sa calibration, et le graphe de ComfyUI. */
export function Carte({ demarrer, workflows, onTuile }: {
  demarrer: { mutate: () => void; isPending: boolean; error: Error | null }; workflows: Record<string, WorkflowDTO>; onTuile?: (tuile: number) => void;
}) {
  return (
    <div className="st-trois">
      <section aria-label="Carte"><h4>Carte</h4><CarteNoeud demarrer={demarrer} /></section>
      <section aria-label="Calibration"><h4>Calibration</h4><CalibrationNoeud onUtiliser={onTuile} /></section>
      <section aria-label="Graphe ComfyUI"><h4>Graphe ComfyUI</h4><GrapheNoeud workflows={workflows} /></section>
    </div>
  );
}
