"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type RushDTO, type WorkflowDTO } from "@/services/api/studio";
import { comparerReglages } from "./assistant";
import { champ, Erreur, nomCourt } from "./champs";
import { Dialogue } from "./dialogue";
import { genreDe } from "./tableau";

/** Le rush complet d'un fichier (recette comprise), où qu'il soit rangé. */
export async function rushDe(chemin: string, projet: string): Promise<RushDTO | null> {
  for (const p of [projet || "-", ""]) {
    const f = (await studioClient.outputs("", nomCourt(chemin), 200, p)).fichiers.find((x) => x.absolu === chemin);
    if (f) return f;
  }
  return null;
}

const ZOOMS = [{ id: "1", label: "Entier" }, { id: "2", label: "×2" }, { id: "4", label: "×4" }];

/**
 * Deux essais côte à côte (audit D4, 2026-12-23) : même instant, même zoom, réglages différents en tête, et un choix qui
 * s'écrit avec sa raison. A commande la lecture ; B se recale quand il s'écarte de plus d'une image.
 */
export function ComparerEssais({ fichiers, choisi, projet, workflows, onGarder, onFermer }: {
  fichiers: string[]; choisi: string; projet: string; workflows: Record<string, WorkflowDTO>;
  /** Celui qui servira à la suite et au montage. */
  onGarder: (f: string) => void; onFermer: () => void;
}) {
  const qc = useQueryClient();
  const [a, setA] = useState(fichiers.includes(choisi) ? choisi : fichiers[fichiers.length - 1]);
  const [b, setB] = useState(() => [...fichiers].reverse().find((f) => f !== a) ?? fichiers[0]);
  const [t, setT] = useState(0);
  const [duree, setDuree] = useState(0);
  const [joue, setJoue] = useState(false);
  const [son, setSon] = useState<"a" | "b" | "non">("a");
  const [zoom, setZoom] = useState("1");
  const [point, setPoint] = useState({ x: 50, y: 50 });
  const [raison, setRaison] = useState("");
  const va = useRef<HTMLVideoElement>(null), vb = useRef<HTMLVideoElement>(null);
  const video = genreDe(a) === "video";
  const recettes = useQuery({ queryKey: ["studio", "essais", a, b], queryFn: async () => Promise.all([rushDe(a, projet), rushDe(b, projet)]), staleTime: 60000 });
  const lignes = comparerReglages(recettes.data?.[0]?.recette, recettes.data?.[1]?.recette, workflows);
  const nom = (f: string) => `Essai ${fichiers.indexOf(f) + 1}`;

  const aller = (x: number) => { const n = Math.min(duree || x, Math.max(0, x)); setT(n); for (const v of [va.current, vb.current]) if (v) v.currentTime = n; };
  const pause = () => { va.current?.pause(); vb.current?.pause(); setJoue(false); };
  const lire = () => {
    if (joue) { pause(); return; }
    const depart = duree && t >= duree - 0.05 ? 0 : t;
    aller(depart); setJoue(true);
    void va.current?.play(); void vb.current?.play();
  };
  useEffect(() => { setJoue(false); setT(0); }, [a, b]);
  // Pendant la lecture, le temps vient de A, image par image ; à l'arrêt, plus rien ne tourne.
  useEffect(() => {
    if (!joue) return;
    let id = 0;
    const tour = () => {
      const x = va.current, y = vb.current;
      if (x) { setT(x.currentTime); if (y && !y.ended && Math.abs(y.currentTime - x.currentTime) > 0.05) y.currentTime = x.currentTime; if (x.ended) { y?.pause(); setJoue(false); return; } }
      id = requestAnimationFrame(tour);
    };
    id = requestAnimationFrame(tour);
    return () => cancelAnimationFrame(id);
  }, [joue]);

  const garder = useMutation({
    mutationFn: async ({ bon, autre }: { bon: string; autre: string }) => {
      const dit = raison.trim();
      for (const [f, verdict, note] of [[bon, "ok", dit], [autre, "refaire", dit || `écarté face à ${nom(bon)}`]] as const) {
        const r = await studioClient.ecrireVerdict(f, verdict, note, "");
        if (!r.success) throw new Error(r.error || "le verdict n'a pas pu s'écrire");
      }
      return bon;
    },
    onSuccess: (bon) => { onGarder(bon); void qc.invalidateQueries({ queryKey: ["studio", "verdict"] }); void qc.invalidateQueries({ queryKey: ["studio", "methode"] }); onFermer(); },
  });

  const style = { transform: `scale(${zoom})`, transformOrigin: `${point.x}% ${point.y}%` };
  const vue = (f: string, cote: "a" | "b") => (
    <figure>
      <div className="st-loupe">
        {video ? <video ref={cote === "a" ? va : vb} src={studioClient.apercuUrl(f)} aria-label={`${cote.toUpperCase()}, ${nom(f)}`} muted={son !== cote} playsInline preload="auto" style={style}
          onLoadedMetadata={cote === "a" ? (e) => setDuree(e.currentTarget.duration || 0) : undefined} />
          : <img src={studioClient.fichierUrl(f)} alt={`${cote.toUpperCase()}, ${nom(f)}`} style={style} />}
      </div>
      <figcaption>
        <label>{cote.toUpperCase()}
          <select aria-label={`Essai ${cote.toUpperCase()}`} value={f} onChange={(e) => (cote === "a" ? setA : setB)(e.target.value)} className={champ}>
            {fichiers.map((x) => <option key={x} value={x} disabled={x === (cote === "a" ? b : a)}>{nom(x)}{x === choisi ? ", celui du montage" : ""}</option>)}
          </select></label>
        <Bouton variante="p" disabled={garder.isPending} onClick={() => garder.mutate(cote === "a" ? { bon: a, autre: b } : { bon: b, autre: a })}>Garder {cote.toUpperCase()}</Bouton>
      </figcaption>
    </figure>
  );

  return (
    <Dialogue titre="Comparer deux essais" large onFermer={() => { pause(); onFermer(); }}>
      <div className="st-duo">{vue(a, "a")}{vue(b, "b")}</div>
      <div className="st-commandes">
        {video && <>
          <Bouton onClick={lire}>{joue ? "Pause" : "Lire les deux"}</Bouton>
          <Bouton petit aria-label="Image précédente" onClick={() => { pause(); aller(t - 1 / 24); }}>−1 image</Bouton>
          <Bouton petit aria-label="Image suivante" onClick={() => { pause(); aller(t + 1 / 24); }}>+1 image</Bouton>
          <input type="range" aria-label="Instant des deux essais" min={0} max={duree || 1} step={1 / 24} value={t} onChange={(e) => { pause(); aller(Number(e.target.value)); }} />
          <output>{t.toFixed(2).replace(".", ",")} s</output>
          <Segment label="Son" valeur={son} onChange={setSon} options={[{ id: "a", label: "Son A" }, { id: "b", label: "Son B" }, { id: "non", label: "Muet" }]} />
        </>}
        <Segment label="Zoom commun" valeur={zoom} onChange={setZoom} options={ZOOMS} />
        {zoom !== "1" && <>
          <label>Gauche, droite<input type="range" aria-label="Zoom, de gauche à droite" min={0} max={100} value={point.x} onChange={(e) => setPoint((p) => ({ ...p, x: Number(e.target.value) }))} /></label>
          <label>Haut, bas<input type="range" aria-label="Zoom, de haut en bas" min={0} max={100} value={point.y} onChange={(e) => setPoint((p) => ({ ...p, y: Number(e.target.value) }))} /></label>
        </>}
      </div>
      <label className="st-label">Pourquoi celui-là ?
        <input aria-label="Raison du choix" value={raison} onChange={(e) => setRaison(e.target.value)} placeholder="le geste est plus lisible, la main reste entière…" className={`${champ} w-full`} /></label>
      <p className="st-note">La raison et les réglages servent aux prochains plans du même genre. L&apos;autre essai reste dans les rushes, noté « à refaire ».</p>
      <Erreur texte={garder.error?.message} />
      {lignes.length > 0 ? (
        <div className="st-tableau"><table>
          <caption>Réglages : {lignes.filter((l) => l.change).length || "aucun"} différent{lignes.filter((l) => l.change).length > 1 ? "s" : ""}</caption>
          <thead><tr><th scope="col">Réglage</th><th scope="col">A</th><th scope="col">B</th></tr></thead>
          <tbody>{lignes.map((l) => <tr key={l.cle} className={l.change ? "change" : ""}><th scope="row">{l.libelle}{l.change ? <span className="sr-only"> (différent)</span> : null}</th><td>{l.a}</td><td>{l.b}</td></tr>)}</tbody>
        </table></div>
      ) : recettes.data && <p className="st-note">{recettes.data.every((r) => r?.recette) ? "Mêmes réglages des deux côtés." : "Un des deux n'a pas gardé ses réglages : rien à comparer."}</p>}
      {recettes.data?.[0]?.recette && recettes.data[1]?.recette && recettes.data[0].recette.consigne !== recettes.data[1].recette.consigne && <p className="text-hermes-gold">La consigne diffère aussi : elle se lit dans « Reprendre ces réglages » de chaque essai.</p>}
    </Dialogue>
  );
}
