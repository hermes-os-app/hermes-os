"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type AnalyseDTO } from "@/services/api/studio";
import { Erreur, nomCourt } from "./champs";

const PHASES: Record<string, string> = {
  telechargement: "Récupération de la vidéo…",
  file: "En file", processeur: "Coupes, caméra, profondeur, squelettes, paroles…", attente_carte: "Attend la carte",
  carte: "Description et mesures sur la carte…", fini: "Fini", echec: "Échec",
};

/** Décortiquer une vidéo de référence : chaque plan avec sa durée, sa caméra mesurée, ce qui s'y passe et ce qui est le
 *  plus grand à l'écran. Né de Bleach (2026-12-20), où la lecture à l'œil avait inversé deux plans. */
export function Decortiqueur({ projet }: { projet: string }) {
  const qc = useQueryClient();
  const videos = useQuery({ queryKey: ["studio", "videos", projet], queryFn: () => studioClient.outputs("video", "", 200, projet), enabled: !!projet });
  const analyses = useQuery({
    queryKey: ["studio", "analyses", projet], queryFn: () => studioClient.analyses(projet), enabled: !!projet,
    refetchInterval: (q) => (q.state.data?.analyses ?? []).some((a) => !["fini", "echec"].includes(a.phase ?? "fini")) ? 5000 : false,
  });
  const [chemin, setChemin] = useState("");
  const [lien, setLien] = useState("");
  const [debut, setDebut] = useState("");
  const [fin, setFin] = useState("");
  const [vision, setVision] = useState(true);
  const [personnages, setPersonnages] = useState("");
  const lancer = useMutation({
    mutationFn: () => studioClient.decortiquer({ projet, ...(lien.trim() ? { url: lien.trim() } : { chemin }), debut: Number(debut) || 0, fin: fin ? Number(fin) : null, vision, personnages }),
    onSuccess: (r) => { if (r.success) setLien(""); return qc.invalidateQueries({ queryKey: ["studio", "analyses", projet] }); },
  });
  if (!projet) return <p>Choisis d&apos;abord un projet : l&apos;analyse se range dans son dossier.</p>;
  const liste = videos.data?.fichiers ?? [];
  return (
    <div className="st-decortiqueur">
      <div className="st-ligne">
        <label>Vidéo
          <select value={chemin} disabled={!!lien.trim()} onChange={(e) => setChemin(e.target.value)}>
            <option value="">—</option>
            {liste.map((r) => <option key={r.chemin} value={r.chemin}>{nomCourt(r.chemin)}</option>)}
          </select>
        </label>
        <label>ou son adresse<input type="url" value={lien} onChange={(e) => setLien(e.target.value)} placeholder="https://…" /></label>
        <label>Début (s)<input inputMode="decimal" value={debut} onChange={(e) => setDebut(e.target.value)} placeholder="0" /></label>
        <label>Fin (s)<input inputMode="decimal" value={fin} onChange={(e) => setFin(e.target.value)} placeholder="tout" /></label>
        <label><input type="checkbox" checked={vision} onChange={(e) => setVision(e.target.checked)} /> Description et mesures (carte)</label>
        <Bouton disabled={!(chemin || lien.trim()) || lancer.isPending} onClick={() => lancer.mutate()}>Décortiquer</Bouton>
      </div>
      <label className="st-personnages">Personnages (qui est qui, pour que la description les nomme)
        <textarea rows={2} value={personnages} onChange={(e) => setPersonnages(e.target.value)}
          placeholder="Rock Lee : coupe au bol noire, combinaison verte, bandages. Gaara : cheveux roux, gourde de sable." />
      </label>
      {lancer.data && !lancer.data.success && <Erreur texte={lancer.data.error ?? "refusé"} />}
      {(analyses.data?.analyses ?? []).map((a) => <Analyse key={a.nom} a={a} />)}
    </div>
  );
}

function Analyse({ a }: { a: AnalyseDTO }) {
  return (
    <section className="st-analyse">
      <h4>{a.nom} — {PHASES[a.phase ?? "fini"] ?? a.phase} · {a.plans.length} plans</h4>
      {a.erreur && <Erreur texte={a.erreur} />}
      <table>
        <thead><tr><th>Plan</th><th>Durée</th><th>Caméra</th><th>Ce qui se passe</th><th>Planche</th></tr></thead>
        <tbody>
          {a.plans.map((p) => (
            <tr key={p.plan}>
              <td>{p.plan}<br /><small>{p.debut}–{p.fin} s</small></td>
              <td>{p.duree} s{p.flash ? " · flash" : ""}</td>
              <td>{p.camera}{p.camera_par_tiers && p.camera_par_tiers.length > 1 ? <small><br />{p.camera_par_tiers.join(" → ")}</small> : null}</td>
              <td>{p.cadrage ? <b>{p.cadrage}. </b> : null}{p.deroule ?? p.action}{p.plus_haut ? <small><br />Le plus haut : {p.plus_haut}</small> : null}{p.paroles?.length ? <small><br />« {p.paroles.join(" ")} »</small> : null}</td>
              <td><img alt={`planche du plan ${p.plan}`} loading="lazy" src={studioClient.vignetteUrl(`${a.dossier}/${p.planche}`)} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
