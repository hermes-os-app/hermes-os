"use client";

import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type BlocDTO, type FicheRendueDTO, type RushDTO, type TableauDTO, type WorkflowDTO } from "@/services/api/studio";
import { voisinsDe } from "./assistant";
import { champ } from "./champs";
import { rushDe } from "./comparaison";
import { EtapeNoeud } from "./etape";
import { dureeLue } from "./film-logique";
import { ficheDeLEssai, FICHE_VIDE, type Fiche, type PlanPrepare } from "./formulaire";
import { AvisDuRush, EnvoyerRush, FichierDuRush } from "./rush-detail";
import { cleDeSource, deplacerBloc, ETAPE_DE, etapesSuivantes, filmDe, genreDuBloc, modifierBloc, modifierFiche, nomDuBloc, resoudre, retirerBloc, type Etat, type Outil } from "./tableau";
import type { Changer } from "./use-tableau";

/** Ce que le Studio sait à un instant, et que toutes ses vues lisent. */
export interface Contexte {
  tableau: TableauDTO; changer: Changer; projet: string; workflows: Record<string, WorkflowDTO>; etatDuBloc: (b: FicheRendueDTO) => Etat;
  pris: string[]; comfy: { arrete: boolean; demarrer: () => void; enCours: boolean }; gardes: string[]; setGardes: (f: (c: string[]) => string[]) => void;
  onAjouterPlans: (p: PlanPrepare[]) => void;
  /** Ouvre l'assistant avec cette demande déjà écrite. */
  onDemander?: (demande: string) => void;
}
type Vue = "reglages" | "avis" | "fichier";
const VUES = [{ id: "reglages", label: "Réglages" }, { id: "avis", label: "Avis" }, { id: "fichier", label: "Fichier" }] as const;

/** Le côté droit, à la même place partout : ce qui est ouvert, puis ses réglages, son avis et son fichier (direction choisie le 2026-12-30). */
export function Droite({ titre, sous, vue, onVue, entete, children }: { titre: ReactNode; sous?: ReactNode; vue?: Vue; onVue?: (v: Vue) => void; entete?: ReactNode; children: ReactNode }) {
  return (
    <aside className="st-droite" aria-label="Fiche">
      <header><h2>{titre}</h2>{sous && <p>{sous}</p>}{entete}</header>
      {vue && onVue && <Segment label="Onglet de la fiche" valeur={vue} onChange={onVue} options={VUES} />}
      <div className="st-corps">{children}</div>
    </aside>
  );
}

const quand = (f: RushDTO) => `${new Date(f.modifie * 1000).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}${f.recette?.duree_s ? `, ${dureeLue(f.recette.duree_s)} de rendu` : ""}`;
const garderPour = (c: Pick<Contexte, "gardes" | "setGardes">, f: RushDTO) => ({
  choisi: c.gardes.includes(f.absolu), onChoisir: (oui: boolean) => c.setGardes((g) => (oui ? [...g, f.absolu] : g.filter((x) => x !== f.absolu))),
});

/** Une étape sans rien dedans, ou un lieu qui n'a pas de réglages. */
export const DroiteVide = ({ titre = "Rien d'ouvert", children }: { titre?: string; children: ReactNode }) => <Droite titre={titre}><div className="st-note">{children}</div></Droite>;

/**
 * Les réglages, l'avis et le fichier d'une étape. `vu` est l'essai qu'on regarde : les réglages affichés sont **les siens**. On ne les
 * écrit dans la fiche qu'à la première retouche, et « Annuler » rend ceux d'avant : regarder un essai ne perd jamais un travail en cours.
 */
export function PanneauEtape({ b, bloc, vu, regarde, onGarder, onSuite, onRetire, titre, entete, children, ...c }: Contexte & {
  b: FicheRendueDTO; bloc?: BlocDTO; /** L'essai affiché. */ vu: string; /** L'opérateur a cliqué cet essai. */ regarde: boolean;
  onGarder: () => void; onSuite: (b: BlocDTO, o: Outil) => void; onRetire?: () => void; titre: ReactNode; entete?: ReactNode; children?: ReactNode;
}) {
  const [vue, setVue] = useState<Vue>("reglages");
  const { data: rush, isLoading } = useQuery({ queryKey: ["studio", "rush", vu], enabled: Boolean(vu), queryFn: () => rushDe(vu, c.projet) });
  const n = b.fichiers.indexOf(vu) + 1, etat = c.etatDuBloc(b);
  const ouverte = vu ? vue : "reglages";
  return (
    <Droite titre={titre} vue={ouverte} onVue={vu ? setVue : undefined} entete={entete}
      sous={vu ? `${b.fichiers.length > 1 ? `Essai ${n} sur ${b.fichiers.length}` : "Un seul essai"}${rush ? `, ${quand(rush)}` : ""}` : "Rien de rendu encore"}>
      {etat.etat !== "pret" && etat.etat !== "faire" && <p role="status" className={`st-etat ${etat.etat}`}>{etat.libelle}{etat.raison ? ` : ${etat.raison}` : ""}</p>}
      {ouverte === "reglages" ? <ReglagesEtape key={`${b.id}:${vu}`} {...{ b, bloc, vu, regarde, rush: rush ?? undefined, lit: isLoading, onGarder, onSuite, onRetire }} {...c}>{children}</ReglagesEtape>
        : !rush ? <p className="st-note">{isLoading ? "Lecture du fichier…" : "Ce fichier n'est plus à sa place : il a été déplacé ou mis à la corbeille."}</p>
          : ouverte === "avis" ? <AvisDuRush key={vu} f={rush} voisins={bloc && genreDuBloc(bloc) === "video" ? voisinsDe(c.tableau, bloc.plan, filmDe(c.tableau)) : undefined} />
            : <FichierDuRush key={vu} f={rush} {...garderPour(c, rush)} />}
    </Droite>
  );
}

function ReglagesEtape({ b, bloc, vu, regarde, rush, lit, onGarder, onSuite, onRetire, children, tableau, changer, projet, workflows, etatDuBloc, pris, comfy, onAjouterPlans, onDemander }: Contexte & {
  b: FicheRendueDTO; bloc?: BlocDTO; vu: string; regarde: boolean; rush?: RushDTO; lit: boolean; onGarder: () => void; onSuite: (b: BlocDTO, o: Outil) => void; onRetire?: () => void; children?: ReactNode;
}) {
  // Sans geste : la fiche en cours si elle a été retouchée depuis l'essai, sinon l'essai.
  const [mode, setMode] = useState<"essai" | "fiche" | null>(null);
  const r = rush?.recette, wr = r && workflows[r.workflow];
  const lienR = bloc && r ? cleDeSource(bloc, wr) : null;
  const essai = r && wr ? ficheDeLEssai(wr, b.workflow, b.fiche, r, bloc?.source ? lienR?.[0] : "") : undefined;
  const lEssai = Boolean(essai) && (mode ? mode === "essai" : regarde || essai!.meme);
  const workflow = lEssai ? r!.workflow : b.workflow, fiche = lEssai ? essai!.fiche : b.fiche;
  const w = workflows[workflow];

  const modifier = (x: Partial<FicheRendueDTO>, muet = false) => changer((t) => (bloc ? modifierBloc(t, b.id, x) : modifierFiche(t, b.id, x)), muet);
  /** La première retouche d'un essai remplace la fiche en cours : elle se défait d'un « Annuler », les frappes suivantes non. */
  const ecrire = (x: { workflow?: string; fiche: Fiche }) => { modifier({ workflow, ...x }, !lEssai || essai!.meme); setMode("fiche"); };
  const etapes = ETAPE_DE[bloc ? bloc.colonne : "bibliotheque"];
  // Une planche se fait sans partir d'un plan ; l'outil de la bibliothèque qui en demande un n'y a pas sa place.
  const outils = Object.fromEntries(Object.entries(workflows).filter(([, x]) => x.etape && etapes.includes(x.etape) && (bloc || x.sortie === "image")));
  const montre = bloc && { ...bloc, workflow, fiche };
  const lien = montre ? cleDeSource(montre, w) : null;
  const { fiche: resolue, attend } = montre ? resoudre(montre, tableau, w, etatDuBloc) : { fiche: { ...fiche, source: "" }, attend: undefined };
  const entree = bloc ? undefined : tableau.bibliotheque.find((x) => x.id === b.id);
  const nomPlan = bloc ? tableau.plans.find((p) => p.id === bloc.plan)?.nom ?? "" : entree?.nom ?? "";
  const sources = lien ? tableau.blocs.filter((x) => x.id !== b.id && genreDuBloc(x) === lien[1] && (x.plan === bloc!.plan || x.choisi))
    .sort((x, y) => Number(y.plan === bloc!.plan) - Number(x.plan === bloc!.plan))
    .map((x) => ({ id: x.id, libelle: `${nomDuBloc(x)} · ${tableau.plans.find((p) => p.id === x.plan)?.nom ?? ""}${x.choisi ? "" : " (pas encore rendu)"}` })) : [];
  const changerOutil = (n: string) => {
    // La consigne et ce que les deux outils ont en commun restent ; les réglages propres à l'ancien partent avec lui.
    const communs = Object.fromEntries(Object.entries(fiche.parametres).filter(([k]) => workflows[n]?.parametres[k]?.genre === w?.parametres[k]?.genre && ["references", "largeur", "hauteur"].includes(k)));
    ecrire({ workflow: n, fiche: { ...fiche, parametres: communs } });
  };
  const n = b.fichiers.indexOf(vu) + 1, garde = !vu || vu === b.choisi;
  const suites = bloc && b.choisi && garde ? etapesSuivantes(bloc) : [];
  if (vu && lit && regarde) return <p className="st-note">Lecture des réglages de l&apos;essai {n}…</p>;
  return <>
    {vu && !lit && <p className="st-origine">
      {!essai ? "Ce fichier est arrivé sans ses réglages : ceux-ci serviront au prochain rendu."
        : lEssai ? <>Les réglages de l&apos;essai {n}. {!essai.meme && <button type="button" className="st-lien" onClick={() => setMode("fiche")}>Revenir aux réglages en cours</button>}</>
          : <>Modifiés depuis l&apos;essai {n}. <button type="button" className="st-lien" onClick={() => setMode("essai")}>Revoir ceux de l&apos;essai</button></>}
    </p>}
    <EtapeNoeud workflows={outils[workflow] ? outils : { ...outils, ...(w ? { [workflow]: w } : {}) }} choisi={workflow} setChoisi={changerOutil}
      fiche={fiche} setFiche={(f: Fiche) => ecrire({ fiche: f })} resolue={resolue} attend={attend}
      sources={sources} source={bloc?.source ?? ""} setSource={bloc ? (id) => changer((t) => modifierBloc(t, b.id, { source: id, raccord_vu: false })) : undefined} cleSource={lien?.[0]}
      suite={bloc?.colonne === "suite"} bibliotheque={tableau.bibliotheque.filter((x) => x.id !== b.id)} pris={pris} projet={projet}
      nomParDefaut={bloc ? `${nomPlan} ${nomDuBloc(montre!)}` : nomPlan} comfy={comfy} dejaRendu={b.fichiers.length > 0} genre={entree?.genre} onDemander={onDemander}
      onAjouter={onAjouterPlans} onRendu={(ids) => modifier({ workflow, fiche, rendus: [...b.rendus, ...ids.filter((i) => !b.rendus.includes(i))] }, true)}
      aussi={!garde && <Bouton onClick={onGarder}>{bloc ? "Garder dans le film" : "Garder cet essai"}</Bouton>} />
    {suites.length > 0 && <div className="st-ensuite" role="group" aria-label="À partir de ce rendu"><span>À partir de ce rendu</span>{suites.map((o) => <Bouton key={o.id} petit title={o.aide} onClick={() => onSuite(bloc!, o)}>{o.nom}</Bouton>)}</div>}
    {children}
    <p className="st-retirer">
      {bloc && tableau.plans.length > 1 && (
        <select aria-label="Ranger cette étape dans un autre plan" value={bloc.plan} onChange={(e) => changer((t) => deplacerBloc(t, b.id, e.target.value))} className={champ}>
          {tableau.plans.map((p, i) => <option key={p.id} value={p.id}>Plan {i + 1}, {p.nom}</option>)}
        </select>
      )}
      <Bouton petit onClick={() => { changer((t) => (bloc ? retirerBloc(t, b.id) : { ...t, bibliotheque: t.bibliotheque.filter((x) => x.id !== b.id) })); onRetire?.(); }}>{bloc ? "Retirer cette étape" : "Retirer du film"}</Bouton>
      <small>Les fichiers restent dans les rushes.</small>
    </p>
  </>;
}

/** Un rush, qu'il soit posé dans le film ou non : son aperçu, puis ses réglages, qui se retouchent et se relancent d'ici. */
export function PanneauRush({ f, clips, onEnvoyer, onReprendre, onRefait, onParti, onOuvrir, ...c }: Contexte & {
  f: RushDTO; clips: RushDTO[]; onEnvoyer: (workflow: string, cle: string, valeur: string) => void; onReprendre: (r: NonNullable<RushDTO["recette"]>) => void;
  /** Un nouvel essai est parti avec ces réglages : le ranger à côté de celui-ci. */
  onRefait: (f: RushDTO, workflow: string, fiche: Fiche, ids: string[]) => void;
  onParti: () => void; /** Le plan ou le personnage qui le contient. */ onOuvrir?: () => void;
}) {
  const [vue, setVue] = useState<Vue>("reglages");
  const r = f.recette;
  const [regle, setRegle] = useState(() => { const { prefixe: _p, ...parametres } = r?.parametres ?? {}; return { workflow: r?.workflow ?? "", fiche: { ...FICHE_VIDE, consigne: r?.consigne ?? "", parametres } as Fiche }; });
  const w = c.workflows[regle.workflow];
  const etapes = Object.values(ETAPE_DE).find((e) => w?.etape && e.includes(w.etape)) ?? [];
  const outils = Object.fromEntries(Object.entries(c.workflows).filter(([k, x]) => k === regle.workflow || (x.etape && etapes.includes(x.etape))));
  const nom = f.plan || f.chemin.split(/[\\/]/).pop()!.replace(/(-audio)?\.[^.]+$/, "").replace(/_/g, " ");
  return (
    <Droite titre={<span translate="no">{nom}</span>} sous={quand(f)} vue={vue} onVue={setVue}
      entete={<div className="st-apercu">
        {f.genre === "video" ? <video src={studioClient.apercuUrl(f.absolu)} poster={studioClient.vignetteUrl(f.absolu)} controls loop playsInline preload="metadata" />
          : f.genre === "image" ? <a href={studioClient.fichierUrl(f.absolu)} target="_blank" rel="noreferrer" title="Ouvrir en taille réelle"><img src={studioClient.fichierUrl(f.absolu)} alt={nom} /></a>
            : <audio src={studioClient.fichierUrl(f.absolu)} controls preload="none" className="w-full" />}
      </div>}>
      {vue === "avis" ? <AvisDuRush f={f} /> : vue === "fichier" ? <FichierDuRush f={f} {...garderPour(c, f)} clips={clips} onParti={onParti} /> : <>
        {r && w ? <EtapeNoeud workflows={outils} choisi={regle.workflow} setChoisi={(n) => setRegle((x) => ({ workflow: n, fiche: { ...x.fiche, parametres: Object.fromEntries(Object.entries(x.fiche.parametres).filter(([k]) => ["references", "largeur", "hauteur"].includes(k) && c.workflows[n]?.parametres[k])) } }))}
          fiche={regle.fiche} setFiche={(fiche) => setRegle((x) => ({ ...x, fiche }))} resolue={{ ...regle.fiche, source: "" }} bibliotheque={c.tableau.bibliotheque} pris={c.pris} projet={c.projet} nomParDefaut={nom}
          suite={Boolean(regle.fiche.parametres.suite)} comfy={c.comfy} dejaRendu onAjouter={c.onAjouterPlans} onRendu={(ids) => onRefait(f, regle.workflow, regle.fiche, ids)} />
          : <p className="st-note">{f.genre === "audio" ? "Un son n'a pas de réglages à reprendre ici." : r ? `L'outil de ce rendu (${r.workflow}) n'est plus au Studio.` : "Ce fichier est arrivé sans ses réglages : il n'a pas été rendu par ce Studio."}</p>}
        <EnvoyerRush f={f} workflows={c.workflows} onEnvoyer={onEnvoyer} />
        <div className="st-rang mt-3">
          {onOuvrir && <button type="button" className="st-lien" onClick={onOuvrir}>Ouvrir là où il est dans le film</button>}
          {r && w && <button type="button" className="st-lien" title="Une étape neuve du film, avec ces réglages" onClick={() => onReprendre(r)}>Reprendre ces réglages dans un nouveau plan</button>}
        </div>
      </>}
    </Droite>
  );
}
