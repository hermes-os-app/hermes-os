"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type GenreMedia, type PlanTableauDTO, type RecetteDTO, type RushDTO } from "@/services/api/studio";
import { etiquetteDuRush, nomLisible } from "./assistant";
import { champ, Erreur, nomCourt, Vignette } from "./champs";
import { Dialogue } from "./dialogue";
import { ChoixProjet, GestionProjets } from "./projets";
import { DroiteVide, PanneauRush, type Contexte } from "./panneau";
import type { Fiche } from "./formulaire";
import type { Colonne } from "./tableau";

const mo = (octets: number) => (octets > 1e9 ? `${(octets / 1073741824).toFixed(1).replace(".", ",")} Go` : `${Math.round(octets / 1048576)} Mo`);

/** Où poser un rush dans le film. */
export type Cible = { genre: "plan"; plan: string; colonne?: Colonne } | { genre: "personnage" | "decor" | "accessoire" };

function Corbeille({ onFermer }: { onFermer: () => void }) {
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["studio", "corbeille"], queryFn: () => studioClient.corbeille() });
  const [pris, setPris] = useState<string[]>([]);
  const [confirme, setConfirme] = useState(false);
  const fini = () => { setPris([]); setConfirme(false); void qc.invalidateQueries({ queryKey: ["studio"] }); };
  const reprendre = useMutation({ mutationFn: (j: string[]) => studioClient.reprendreRushes(j), onSettled: fini });
  const vider = useMutation({ mutationFn: (j: string[]) => studioClient.viderCorbeille(j), onSettled: fini });
  const elements = data?.elements ?? [];
  const vises = pris.length ? pris : elements.map((e) => e.jeton);
  const poids = elements.filter((e) => vises.includes(e.jeton)).reduce((s, e) => s + e.octets, 0);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Bouton petit onClick={onFermer}>Retour aux rushes</Bouton>
        {elements.length > 0 && <>
          <Bouton petit variante="p" disabled={!pris.length || reprendre.isPending} onClick={() => reprendre.mutate(pris)}>Reprendre{pris.length ? ` (${pris.length})` : ""}</Bouton>
          {confirme ? (
            <span className="flex flex-wrap items-center gap-2 text-corps text-hermes-alarm">{vises.length} rush{vises.length > 1 ? "es" : ""}, {mo(poids)} : suppression définitive, sans retour.
              <Bouton petit variante="a" disabled={vider.isPending} onClick={() => vider.mutate(vises)}>Supprimer pour toujours</Bouton>
              <Bouton petit onClick={() => setConfirme(false)}>Garder</Bouton></span>
          ) : <Bouton petit onClick={() => setConfirme(true)}>{pris.length ? "Supprimer la sélection…" : "Vider la corbeille…"}</Bouton>}
        </>}
        <span className="text-corps text-hermes-muted">{elements.length ? `${mo(data!.octets)} gardés. ` : "La corbeille est vide. "}Chaque rush y reste {data?.jours ?? 30} jours.</span>
      </div>
      <Erreur texte={(error as Error | null)?.message ?? (reprendre.data && !reprendre.data.success ? reprendre.data.error : vider.data && !vider.data.success ? vider.data.error : null)} />
      <ul className="st-vignettes">
        {elements.map((e) => (
          <li key={e.jeton}>
            <button type="button" aria-pressed={pris.includes(e.jeton)} onClick={() => setPris((p) => (p.includes(e.jeton) ? p.filter((x) => x !== e.jeton) : [...p, e.jeton]))}>
              <Vignette valeur={e.absolu} genre={/\.(mp4|webm|mov)$/i.test(e.nom) ? "video" : /\.(wav|mp3|flac)$/i.test(e.nom) ? "audio" : "image"} grande />
              <b>{nomLisible(e.nom)}</b><small>{e.projet || "sans projet"} · encore {e.jours_restants} j</small>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Trier un par un, au clavier : → garde, ← envoie à la corbeille, ↑ revient. */
function Tri({ rushes, onGarder, onFermer }: { rushes: RushDTO[]; onGarder: (f: RushDTO) => void; onFermer: () => void }) {
  const qc = useQueryClient();
  const [i, setI] = useState(0);
  const [choix, setChoix] = useState<Record<string, "garde" | "jete">>({});
  const jetes = rushes.filter((f) => choix[f.chemin] === "jete");
  const f = rushes[i];
  const decider = (x: "garde" | "jete") => { if (!f) return; setChoix((c) => ({ ...c, [f.chemin]: x })); if (x === "garde" && f.genre !== "image") onGarder(f); setI((n) => n + 1); };
  const jeter = useMutation({
    // Rien ne part pendant le tri : le dernier geste envoie tout, et l'opérateur peut encore revenir en arrière.
    mutationFn: () => studioClient.jeterRushes(jetes.map((x) => x.chemin)),
    onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ["studio"] }); if (r.success && !r.refus.length) onFermer(); },
  });
  useEffect(() => {
    const t = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") decider("garde"); else if (e.key === "ArrowLeft") decider("jete"); else if (e.key === "ArrowUp") setI((n) => Math.max(0, n - 1)); else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", t);
    return () => window.removeEventListener("keydown", t);
  });
  return (
    <Dialogue titre={f ? `Trier, ${i + 1} sur ${rushes.length}` : "Tri terminé"} large onFermer={onFermer} pied={f ? <>
      <Bouton disabled={!i} onClick={() => setI((n) => n - 1)}>Revenir</Bouton>
      <Bouton onClick={() => decider("jete")}>← Corbeille</Bouton>
      <Bouton variante="p" onClick={() => decider("garde")}>Garder →</Bouton>
    </> : <>
      <Bouton onClick={() => setI(rushes.length - 1)}>Revenir</Bouton>
      <Bouton variante="p" disabled={jeter.isPending} onClick={() => (jetes.length ? jeter.mutate() : onFermer())}>{jetes.length ? `Mettre ${jetes.length} rush${jetes.length > 1 ? "es" : ""} à la corbeille` : "Terminer"}</Bouton>
    </>}>
      {f ? <>
        {f.genre === "video" ? <video key={f.absolu} src={studioClient.apercuUrl(f.absolu)} autoPlay loop muted playsInline controls className="st-grand" />
          : f.genre === "image" ? <img src={studioClient.fichierUrl(f.absolu)} alt={nomCourt(f.chemin)} className="st-grand" /> : <audio key={f.absolu} src={studioClient.fichierUrl(f.absolu)} autoPlay controls className="w-full" />}
        <p className="mt-2 text-corps text-hermes-muted">{f.chemin}{choix[f.chemin] ? ` · ${choix[f.chemin] === "jete" ? "vers la corbeille" : "gardé"}` : ""}</p>
      </> : <p className="text-hermes-text">{rushes.length - jetes.length} gardés, {jetes.length} à la corbeille. Les vidéos et les sons gardés sont cochés pour le montage.</p>}
      <Erreur texte={jeter.data?.error || jeter.error?.message} />
    </Dialogue>
  );
}

/** Ranger une sélection dans le film : sur un plan, ou parmi les personnages et décors. */
function VersCanevas({ plans, images, onPoser }: { plans: PlanTableauDTO[]; images: boolean; onPoser: (c: Cible) => void }) {
  const [plan, setPlan] = useState("");
  const [colonne, setColonne] = useState("");
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <select aria-label="Mettre dans le film" value={plan} onChange={(e) => setPlan(e.target.value)} className={champ}>
        <option value="">Chacun sur un nouveau plan</option>
        {plans.map((p) => <option key={p.id} value={p.id}>Plan : {p.nom}</option>)}
        {images && <option value="personnage">Personnage</option>}
        {images && <option value="decor">Décor</option>}
        {images && <option value="accessoire">Accessoire</option>}
      </select>
      {!["personnage", "decor", "accessoire"].includes(plan) && (
        <select aria-label="Colonne" value={colonne} onChange={(e) => setColonne(e.target.value)} className={champ}>
          <option value="">Colonne selon le fichier</option><option value="image">Image</option><option value="video">Vidéo</option><option value="suite">Suite</option><option value="finition">Finition</option>
        </select>
      )}
      <Bouton petit variante="p" onClick={() => onPoser(plan === "personnage" || plan === "decor" || plan === "accessoire" ? { genre: plan } : { genre: "plan", plan, ...(colonne ? { colonne: colonne as Colonne } : {}) })}>Mettre dans le film</Bouton>
    </span>
  );
}

/** Tous les rendus : chercher, trier, renommer, ranger, jeter, et poser dans le film (demandé le 2026-12-16). Un seul choisi, son
 *  aperçu, ses réglages, son avis et son fichier s'ouvrent à droite, comme pour un plan (2026-12-30). */
export function Rushes({ contexte, onRetour, onEnvoyer, onReprendre, onRefait, onPoser, onOuvrirDans }: {
  contexte: Contexte; onRetour?: () => void;
  onEnvoyer: (workflow: string, cle: string, valeur: string) => void;
  onReprendre: (r: RecetteDTO) => void;
  onRefait: (f: RushDTO, workflow: string, fiche: Fiche, ids: string[]) => void;
  onPoser: (rushes: RushDTO[], cible: Cible) => void;
  /** Le geste qui ouvre l'étape ou la planche où ce fichier est posé, s'il l'est. */
  onOuvrirDans: (f: RushDTO) => (() => void) | undefined;
}) {
  const { projet, gardes: choix, setGardes: setChoix } = contexte, plans = contexte.tableau.plans;
  const qc = useQueryClient();
  const [genre, setGenre] = useState<GenreMedia | "tout">("tout");
  const [cherche, setCherche] = useState("");
  const [limite, setLimite] = useState(60);
  const [filtre, setFiltre] = useState(projet || "-");
  const [vue, setVue] = useState<"rushes" | "corbeille" | "tri">("rushes");
  const [selection, setSelection] = useState<string[]>([]);
  const [cible, setCible] = useState("");
  const [annulable, setAnnulable] = useState<string[]>([]);
  useEffect(() => { setFiltre(projet || "-"); setSelection([]); }, [projet]);
  const { data, error } = useQuery({
    queryKey: ["studio", "outputs", genre, cherche, limite, filtre],
    queryFn: () => studioClient.outputs(genre === "tout" ? "" : genre, cherche, limite, filtre),
    refetchInterval: 20000, placeholderData: (x) => x,
  });
  const fichiers = useMemo(() => data?.fichiers ?? [], [data]);
  const pris = fichiers.filter((f) => selection.includes(f.chemin));
  const actif = pris.length === 1 ? pris[0] : undefined;
  const relire = () => void qc.invalidateQueries({ queryKey: ["studio"] });
  const jeter = useMutation({
    mutationFn: () => studioClient.jeterRushes(pris.map((f) => f.chemin)),
    onSuccess: (r) => { setAnnulable(r.jetons); setSelection([]); relire(); },
  });
  const reprendre = useMutation({ mutationFn: () => studioClient.reprendreRushes(annulable), onSuccess: () => { setAnnulable([]); relire(); } });
  const deplacer = useMutation({
    mutationFn: async () => { for (const f of pris) { const r = await studioClient.deplacerRush(f.chemin, cible); if (!r.success) throw new Error(r.error); } },
    onSettled: () => { setSelection([]); relire(); },
  });
  const telegram = useMutation({
    mutationFn: async () => { const r = []; for (const f of pris) r.push({ f, ...(await studioClient.telegram(f.absolu)) }); return r; },
  });
  // Maj + clic prend tout ce qui est entre les deux.
  const cocher = (f: RushDTO, plage: boolean) => setSelection((s) => {
    if (plage && s.length) {
      const a = fichiers.findIndex((x) => x.chemin === s[s.length - 1]), b = fichiers.indexOf(f);
      return [...new Set([...s, ...fichiers.slice(Math.min(a, b), Math.max(a, b) + 1).map((x) => x.chemin)])];
    }
    return s.includes(f.chemin) ? s.filter((x) => x !== f.chemin) : [...s, f.chemin];
  });

  if (vue === "corbeille") return <><section className="st-centre defile" aria-label="Rushes"><Corbeille onFermer={() => setVue("rushes")} /></section><DroiteVide titre="Corbeille">Un rush jeté se reprend pendant 30 jours.</DroiteVide></>;
  return <>
    <section className="st-centre defile space-y-3" aria-label="Rushes">
      <div className="st-rang"><h2>{filtre === projet && projet ? "Tous les rushes du film" : "Rushes"}</h2>{onRetour && <Bouton petit onClick={onRetour}>Revenir au plan</Bouton>}</div>
      <div className="flex flex-wrap items-center gap-2">
        <Segment label="Genre" valeur={genre} onChange={setGenre} options={[{ id: "tout", label: "Tout" }, { id: "image", label: "Images" }, { id: "video", label: "Vidéos" }, { id: "audio", label: "Sons" }]} />
        <ChoixProjet tous label="Rushes du projet" valeur={filtre} onChange={(p) => { setFiltre(p); setSelection([]); }} />
        <GestionProjets choisi={filtre} onChoisir={setFiltre} />
        <input aria-label="Chercher un rendu" placeholder="chercher…" value={cherche} onChange={(e) => setCherche(e.target.value)} className={`${champ} min-w-[140px] flex-1`} />
        <Bouton petit disabled={!fichiers.length} onClick={() => setVue("tri")}>Trier un par un</Bouton>
        <Bouton petit onClick={() => setVue("corbeille")}>Corbeille</Bouton>
      </div>
      <Erreur texte={(error as Error | null)?.message ?? data?.error} />

      {pris.length > 0 && (
        <div className="st-selection" role="toolbar" aria-label="Sélection">
          <b>{pris.length} choisi{pris.length > 1 ? "s" : ""}</b>
          <VersCanevas plans={plans} images={pris.every((f) => f.genre === "image")} onPoser={(c) => { onPoser(pris.filter((f) => f.genre !== "audio"), c); setSelection([]); }} />
          {/* Pour un seul rush, ces gestes sont à droite, sous « Fichier ». */}
          {pris.length > 1 && <>
          {pris.some((f) => f.genre !== "image") && <Bouton petit onClick={() => setChoix((c) => [...new Set([...c, ...pris.filter((f) => f.genre !== "image").map((f) => f.absolu)])])}>Garder pour le montage</Bouton>}
          <span className="flex items-center gap-1.5"><ChoixProjet label="Déplacer vers le projet" valeur={cible} onChange={setCible} />
            <Bouton petit disabled={deplacer.isPending} onClick={() => deplacer.mutate()}>{deplacer.isPending ? "Déplacement…" : "Déplacer"}</Bouton></span>
          <Bouton petit disabled={telegram.isPending} onClick={() => telegram.mutate()}>{telegram.isPending ? "Envoi…" : "Telegram"}</Bouton>
          </>}
          <Bouton petit disabled={jeter.isPending} onClick={() => jeter.mutate()}>Mettre à la corbeille</Bouton>
          <Bouton petit onClick={() => setSelection([])}>Tout décocher</Bouton>
        </div>
      )}
      {annulable.length > 0 && (
        <p role="status" className="flex items-center gap-2 text-corps text-hermes-text">{annulable.length} à la corbeille.
          <Bouton petit disabled={reprendre.isPending} onClick={() => reprendre.mutate()}>Annuler</Bouton></p>
      )}
      {telegram.data && <p className="text-corps text-hermes-muted">{telegram.data.filter((r) => r.envoye).length} sur {telegram.data.length} partis sur Telegram{telegram.data.filter((r) => !r.envoye).map((r) => ` ; ${nomCourt(r.f.chemin)} : ${r.raison ?? "pas envoyé"}`)}</p>}
      <Erreur texte={(jeter.data?.refus.length ? jeter.data.error : jeter.error?.message) ?? deplacer.error?.message ?? (telegram.error as Error | null)?.message ?? (reprendre.data && !reprendre.data.success ? reprendre.data.error : null)} />

          {!data && !error && <p className="text-corps text-hermes-dim">Lecture du dossier…</p>}
          {data && !fichiers.length && <p className="text-corps text-hermes-muted">Aucun rendu ici.</p>}
          <ul className="st-vignettes">
            {fichiers.map((f) => {
              const e = etiquetteDuRush(f);
              return (
                <li key={f.chemin}>
                  <button type="button" title={f.chemin} aria-pressed={selection.includes(f.chemin)} className={choix.includes(f.absolu) ? "garde" : ""} onClick={(x) => cocher(f, x.shiftKey)}>
                    <Vignette valeur={f.absolu} genre={f.genre} grande />
                    <b>{e.titre}</b>
                    <small>{e.type}{filtre === "" && f.projet ? ` · ${f.projet}` : ""}</small>
                    {e.fichier && <small>{e.fichier}</small>}
                    <small>{new Date(f.modifie * 1000).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}{choix.includes(f.absolu) ? " · au montage" : ""}</small>
                  </button>
                </li>
              );
            })}
          </ul>
          {data && fichiers.length < (data.total ?? 0) && <p className="mt-2 flex items-center gap-2 text-corps text-hermes-muted">{fichiers.length} sur {data.total} <Bouton petit onClick={() => setLimite((l) => Math.min(2000, l + 120))}>En voir plus</Bouton></p>}
      {vue === "tri" && <Tri rushes={pris.length > 1 ? pris : fichiers} onFermer={() => { setVue("rushes"); setSelection([]); }} onGarder={(f) => setChoix((c) => (c.includes(f.absolu) ? c : [...c, f.absolu]))} />}
    </section>
    {actif ? <PanneauRush key={actif.chemin} {...contexte} f={actif} clips={fichiers.filter((x) => x.genre === "video")} onEnvoyer={onEnvoyer} onReprendre={onReprendre} onRefait={onRefait}
      onParti={() => setSelection([])} onOuvrir={onOuvrirDans(actif)} />
      : <DroiteVide titre={pris.length ? `${pris.length} rushes choisis` : "Aucun rush choisi"}>{pris.length ? "Ce qui vaut pour tous est au-dessus des vignettes. Choisis-en un seul pour voir ses réglages." : "Clique un rush : son aperçu, ses réglages, son avis et son fichier s'ouvrent ici. Maj + clic en prend plusieurs."}</DroiteVide>}
  </>;
}
