"use client";

import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type GenreMedia, type RushDTO, type WorkflowDTO } from "@/services/api/studio";
import { champ, Erreur, nomCourt } from "./champs";
import { Defauts, type Voisins } from "./defauts";
import { Dialogue } from "./dialogue";
import { destinations } from "./formulaire";
import { ChoixProjet } from "./projets";
import { OUTILS } from "./tableau";
import { Verdict } from "./verdict";

/** L'envoi le plus courant de chaque genre, en un geste ; les autres sont dans la liste. */
const PREMIER: Record<GenreMedia, { workflow: string; cle: string; libelle: string }> = {
  image: { workflow: "h3_brouillon", cle: "premiere_image", libelle: "En faire une vidéo" },
  video: { workflow: "recavsr", cle: "video", libelle: "Agrandir" },
  audio: { workflow: "h3_brouillon", cle: "voix", libelle: "Voix guide d'un brouillon" },
};

/** Mettre la vidéo affichée à un instant : le contrôle est à droite, l'image à sa gauche. */
const allerA = (t: number) => document.querySelectorAll<HTMLVideoElement>(".st-vue video, .st-apercu video").forEach((v) => { v.pause(); v.currentTime = t; });

/** L'onglet « Avis » : le verdict, et les instants que le contrôle automatique propose de regarder. */
export function AvisDuRush({ f, voisins }: { f: RushDTO; /** Les plans d'avant et d'après dans le film : le contrôle compare la lumière au raccord. */ voisins?: Voisins }) {
  const [compare, setCompare] = useState(false);
  // Un plan corrigé se juge à côté de l'original : sa recette garde le plan d'origine (demande de l'opérateur, 2026-12-11).
  const r = f.recette, avant = r?.workflow === "h3_visages" && typeof r.parametres.video === "string" ? r.parametres.video : "";   // chemin d'un rendu ou nom d'un fichier déposé
  if (f.genre === "audio") return <p className="st-note">Un son s&apos;écoute : il n&apos;a pas de verdict.</p>;
  return (
    <div className="space-y-4">
      <Verdict chemin={f.absolu} video={f.genre === "video"} />
      {f.genre === "video" && avant && <Bouton onClick={() => setCompare(true)}>Voir avant et après la correction</Bouton>}
      {f.genre === "video" && <Defauts chemin={f.absolu} voisins={voisins} onAller={allerA} />}
      {compare && <Dialogue titre="Avant et après" large onFermer={() => setCompare(false)}><AvantApres avant={studioClient.apercuUrl(avant)} apres={studioClient.apercuUrl(f.absolu)} /></Dialogue>}
    </div>
  );
}

/** Envoyer un rush à l'étape suivante : le geste courant, puis tous les réglages qui acceptent ce genre de fichier. */
export function EnvoyerRush({ f, workflows, onEnvoyer }: { f: RushDTO; workflows: Record<string, WorkflowDTO>; onEnvoyer: (workflow: string, cle: string, valeur: string) => void }) {
  const prevu = PREMIER[f.genre];
  // Sans H3, l'étape « Vidéo » de ce PC est LTX 2.5 : le geste courant y mène aussi.
  const premier = { ...prevu, workflow: prevu.workflow === "h3_brouillon" ? OUTILS.find((o) => o.id === "video")?.workflow ?? prevu.workflow : prevu.workflow };
  return (
    <div className="st-ensuite" role="group" aria-label="À partir de ce rush">
      {workflows[premier.workflow] && <Bouton onClick={() => onEnvoyer(premier.workflow, premier.cle, f.absolu)}>{premier.libelle}</Bouton>}
      <select aria-label="Envoyer vers" value="" className={`${champ} min-w-0 flex-1`} onChange={(e) => { const [w, cle] = e.target.value.split("|"); if (w) onEnvoyer(w, cle, f.absolu); }}>
        <option value="">Envoyer vers…</option>
        {destinations(workflows, f.genre).map((d) => <option key={`${d.workflow}|${d.cle}`} value={`${d.workflow}|${d.cle}`}>{d.libelle}</option>)}
      </select>
    </div>
  );
}

/** L'onglet « Fichier » : l'ouvrir, le sortir, le renommer, le ranger, le jeter. */
export function FichierDuRush({ f, choisi, onChoisir, clips, onParti }: {
  f: RushDTO; choisi: boolean; onChoisir: (oui: boolean) => void; clips?: RushDTO[];
  /** Le rush a changé de nom, de place, ou il est à la corbeille. */
  onParti?: () => void;
}) {
  const telegram = useMutation({ mutationFn: () => studioClient.telegram(f.absolu) });
  const lecteur = useMutation({ mutationFn: () => studioClient.ouvrirDansLeLecteur(f.absolu) });
  return (
    <div className="space-y-4">
      <p className="break-all b-mono text-corps text-hermes-muted">{f.chemin}<br />{(f.octets / 1048576).toFixed(1)} Mo, {new Date(f.modifie * 1000).toLocaleString("fr-FR")}</p>
      <div className="flex flex-wrap items-center gap-2">
        {f.genre !== "audio" && <Bouton petit onClick={() => lecteur.mutate()} disabled={lecteur.isPending}>Ouvrir dans le lecteur</Bouton>}
        <a className="b-bouton s" href={studioClient.fichierUrl(f.absolu)} download={nomCourt(f.chemin)}>Télécharger</a>
        <Bouton petit onClick={() => telegram.mutate()} disabled={telegram.isPending}>{telegram.isPending ? "Envoi…" : "Envoyer sur Telegram"}</Bouton>
      </div>
      {telegram.data && <p role="status" className="st-note">{telegram.data.envoye ? "Parti sur Telegram, fichier natif." : `Pas envoyé : ${telegram.data.raison ?? "raison inconnue"}`}</p>}
      <Erreur texte={telegram.error ? String(telegram.error) : null} />
      {lecteur.data && !lecteur.data.ouvert && <p className="st-note">Pas ouvert : {lecteur.data.raison}</p>}
      <Erreur texte={lecteur.error ? String(lecteur.error) : null} />
      {f.genre !== "image" && <label className="flex items-center gap-2 text-corps text-hermes-text"><input type="checkbox" checked={choisi} onChange={(e) => onChoisir(e.target.checked)} />Garder pour le montage</label>}
      <Ranger f={f} onParti={onParti} />
      {f.genre === "video" && clips && <Recoller f={f} clips={clips.filter((c) => c.absolu !== f.absolu)} />}
    </div>
  );
}

/** Ranger le rush dans un autre projet : sa jumelle muette, sa vignette et sa recette suivent (2026-12-12). */
function Ranger({ f, onParti }: { f: RushDTO; onParti?: () => void }) {
  const qc = useQueryClient();
  const [cible, setCible] = useState(f.projet ?? "");
  const deplacer = useMutation({
    mutationFn: () => studioClient.deplacerRush(f.chemin, cible),
    onSuccess: (r) => { if (r.success) { void qc.invalidateQueries({ queryKey: ["studio"] }); onParti?.(); } },
  });
  const [nom, setNom] = useState<string | null>(null);
  const renommer = useMutation({
    mutationFn: () => studioClient.renommerRush(f.chemin, nom!.trim()),
    onSuccess: (r) => { if (r.success) { setNom(null); void qc.invalidateQueries({ queryKey: ["studio"] }); onParti?.(); } },
  });
  const jeter = useMutation({
    mutationFn: () => studioClient.jeterRushes([f.chemin]),
    onSuccess: (r) => { if (r.success) { void qc.invalidateQueries({ queryKey: ["studio"] }); onParti?.(); } },
  });
  return (
    <div className="flex flex-wrap items-center gap-2 text-corps text-hermes-muted">
      {nom === null ? <Bouton petit onClick={() => setNom(nomCourt(f.chemin).replace(/(-audio)?\.[^.]+$/, ""))}>Renommer</Bouton> : (
        <span className="flex w-full items-center gap-2">
          <input aria-label="Nouveau nom du rush" autoFocus value={nom} onChange={(e) => setNom(e.target.value)} className={`${champ} min-w-0 flex-1`}
            onKeyDown={(e) => { if (e.key === "Enter" && nom.trim()) renommer.mutate(); }} />
          <Bouton petit variante="p" disabled={!nom.trim() || renommer.isPending} onClick={() => renommer.mutate()}>Renommer</Bouton>
          <Bouton petit onClick={() => setNom(null)}>Annuler</Bouton>
        </span>
      )}
      <Bouton petit disabled={jeter.isPending} title="Reprenable pendant 30 jours" onClick={() => jeter.mutate()}>Corbeille</Bouton>
      <Erreur texte={[renommer, jeter].map((x) => (x.data && !x.data.success ? x.data.error : x.error?.message)).filter(Boolean)[0]} />
      Ranger dans
      <ChoixProjet label="Ranger dans le projet" valeur={cible} onChange={setCible} />
      <Bouton petit disabled={cible === (f.projet ?? "") || deplacer.isPending} onClick={() => deplacer.mutate()}>
        {deplacer.isPending ? "Déplacement…" : "Déplacer"}</Bouton>
      <Erreur texte={deplacer.data && !deplacer.data.success ? deplacer.data.error : deplacer.error?.message} />
    </div>
  );
}

/** Recoller cette suite derrière son clip source (continuation sans couture, 2026-12-12) : la voie de qualité quand le
 *  clip est agrandi, la suite passant d'abord par ReCaVSR. Toujours depuis les morceaux d'origine. */
function Recoller({ f, clips }: { f: RushDTO; clips: RushDTO[] }) {
  const qc = useQueryClient();
  const [source, setSource] = useState("");
  const [recouvrement, setRecouvrement] = useState(22);
  const [fin, setFin] = useState(0);
  const [taille, setTaille] = useState<"clip" | "suite">("clip");
  const recoller = useMutation({
    mutationFn: () => studioClient.recollerContinuation({ source, suite: f.absolu, recouvrement, fin_s: fin, taille }),
    onSuccess: (r) => { if (r.success) void qc.invalidateQueries({ queryKey: ["studio"] }); },
  });
  return (
    <details className="text-corps text-hermes-muted">
      <summary className="cursor-pointer">Recoller derrière un clip (continuation)</summary>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <select aria-label="Clip source" value={source} onChange={(e) => setSource(e.target.value)} className={`${champ} max-w-[260px]`}>
          <option value="">Clip source…</option>
          {clips.map((c) => <option key={c.absolu} value={c.absolu}>{nomCourt(c.chemin)}</option>)}
        </select>
        <label className="flex items-center gap-1">recouvrement
          <input aria-label="Images de recouvrement" type="number" min={5} max={56} step={17} value={recouvrement}
            onChange={(e) => setRecouvrement(Number(e.target.value))} className={`${champ} w-16`} /></label>
        <label className="flex items-center gap-1">fin gardée (s, 0 = tout)
          <input aria-label="Fin gardée du clip" type="number" min={0} step={0.04} value={fin}
            onChange={(e) => setFin(Number(e.target.value))} className={`${champ} w-20`} /></label>
        <select aria-label="Taille du fichier recollé" value={taille} onChange={(e) => setTaille(e.target.value as "clip" | "suite")} className={champ}>
          <option value="clip">à la taille du clip</option>
          <option value="suite">à la taille de cette suite (sans agrandir)</option>
        </select>
        <Bouton petit disabled={!source || recoller.isPending} onClick={() => recoller.mutate()}>
          {recoller.isPending ? "Recollage…" : "Recoller"}</Bouton>
      </div>
      <p className="mt-1">Le clip jusqu&apos;au début du recouvrement, puis cette suite, en un fichier « _recolle » à la taille du clip.
        Clip et suite de même taille : rien n&apos;est agrandi. Clip agrandi : agrandis d&apos;abord la suite, ou recolle à la taille de la suite.</p>
      {recoller.data?.success && <p className="mt-1 text-hermes-text">Recollé : raccord à {recoller.data.raccord_s?.toFixed(2)} s (image {recoller.data.raccord_image}){recoller.data.agrandi ? ", suite étirée à la taille du clip" : ""}.</p>}
      <Erreur texte={recoller.data && !recoller.data.success ? recoller.data.error : recoller.error?.message} />
    </details>
  );
}

/** Les deux plans lus ensemble, depuis le même instant : un défaut de visage se voit à la même image. */
export function AvantApres({ avant, apres, legendes = ["Avant", "Après"] }: { avant: string; apres: string; legendes?: [string, string] }) {
  const a = useRef<HTMLVideoElement>(null);
  const b = useRef<HTMLVideoElement>(null);
  const lire = () => {
    for (const v of [a.current, b.current]) { if (v) { v.currentTime = b.current?.currentTime ?? 0; void v.play(); } }
  };
  const pause = () => { a.current?.pause(); b.current?.pause(); };
  return (
    <div className="space-y-1.5">
      <div className="grid grid-cols-2 gap-1.5">
        <figure><video ref={a} src={avant} muted preload="metadata" className="max-h-[460px] w-full bg-black" /><figcaption className="text-corps text-hermes-muted">{legendes[0]}</figcaption></figure>
        <figure><video ref={b} src={apres} controls preload="metadata" className="max-h-[460px] w-full bg-black" onPlay={() => { if (a.current?.paused) lire(); }} onPause={pause} /><figcaption className="text-corps text-hermes-muted">{legendes[1]}</figcaption></figure>
      </div>
      <div className="flex gap-2"><Bouton petit onClick={lire}>Lire les deux</Bouton><Bouton petit onClick={pause}>Pause</Bouton></div>
    </div>
  );
}
