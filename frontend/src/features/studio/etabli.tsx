"use client";

import { useState, type ReactNode } from "react";
import { Bouton } from "@/components/braise";
import type { BlocDTO, EntreeBibliothequeDTO, FicheRendueDTO } from "@/services/api/studio";
import { champ } from "./champs";
import { Essais } from "./fiche";
import { blocAOuvrir, blocsDe, dureeLue, ETAPES, motDeLEtape, type EtatDuPlan, type IdEtape } from "./film-logique";
import { GrandeVue } from "./grande-vue";
import { DroiteVide, PanneauEtape, type Contexte } from "./panneau";
import { deplacerPlan, GENRES, modifierBloc, modifierFiche, modifierPlan, nomDuBloc, OUTILS, retirerPlan, type Etat, type Outil } from "./tableau";

/** Ce que font les étapes facultatives, dit avant de les ouvrir. */
const outil = (id: string) => OUTILS.find((o) => o.id === id)!;
/** Un outil que ce PC ne sait pas rendre n'est plus dans la liste : « Finition » cherchait « Corriger les visages » et faisait tomber tout
 *  l'écran (carte de 8 Go, 2026-12-29). */
const propose = (id: string) => OUTILS.some((o) => o.id === id);

/** Une ligne d'action : ce que ça fait, et le geste. */
function Ligne({ nom, aide, geste, inactif, onClick }: { nom: string; aide: string; geste: string; inactif?: boolean; onClick: () => void }) {
  return <li><div><p>{nom}</p><small>{aide}</small></div><Bouton petit aria-label={`${geste} : ${nom}`} disabled={inactif} onClick={onClick}>{geste}</Bouton></li>;
}

/**
 * Le centre et le côté droit d'une étape ou d'une planche : l'image en grand, ses essais à côté, et tout ce qui s'y règle à droite.
 * Cliquer un essai le montre ; c'est « Garder » qui change celui du film.
 */
function Poste({ b, bloc, apercu = "", nom, legende, titre, entete, tete, pied, panneau, onSuite, onRetire, ...c }: Contexte & {
  b?: FicheRendueDTO; bloc?: BlocDTO; apercu?: string; nom: string; legende: (choisi: string) => string | undefined; titre: ReactNode; entete?: ReactNode; tete: ReactNode; pied?: ReactNode;
  /** Sans étape ouverte, ce que le côté droit propose ; sinon, ce qui s'ajoute sous ses réglages. */
  panneau?: ReactNode; onSuite: (b: BlocDTO, o: Outil) => void; onRetire?: () => void;
}) {
  const [clic, setClic] = useState<string | null>(null);
  const regarde = Boolean(b && clic && b.fichiers.includes(clic));
  const vu = regarde ? clic! : b?.choisi ?? "", etat = b && c.etatDuBloc(b);
  const garder = (f: string) => { c.changer((t) => (bloc ? modifierBloc(t, b!.id, { choisi: f }) : modifierFiche(t, b!.id, { choisi: f }))); setClic(null); };
  return <>
    <section className="st-centre" aria-label={nom}>
      {tete}
      <div className="st-poste">
        <GrandeVue bloc={b ? { choisi: vu } : undefined} apercu={apercu} etat={regarde ? undefined : etat} nom={nom} legende={legende(vu || apercu)} />
        {b && <Essais b={b} vu={!regarde && etat?.etat === "cours" ? "" : vu} etat={etat} projet={c.projet} workflows={c.workflows} onVoir={setClic} onGarder={garder} />}
      </div>
      {pied}
    </section>
    {b ? <PanneauEtape key={b.id} {...c} b={b} bloc={bloc} vu={vu} regarde={regarde} onGarder={() => garder(vu)} onSuite={onSuite} onRetire={onRetire} titre={titre} entete={entete}>{panneau}</PanneauEtape> : panneau}
  </>;
}

/** Un plan : son nom, ses quatre étapes, l'image de celle qui est ouverte. Une étape vide dit ce qu'elle attend ; une étape faite se refait. */
export function Etabli({ p, dernier, etape, onEtape, bloc, onBloc, etats, onAjouter, onMontage, onBruitages, onRushes, onRaccord, secondes, ...c }: Contexte & {
  p: EtatDuPlan; dernier: boolean; etape: IdEtape; onEtape: (e: IdEtape) => void; bloc?: string; onBloc: (id: string) => void; etats: Record<string, Etat>;
  onAjouter: (o: Outil, depuis?: BlocDTO, plan?: string) => void;
  onMontage: () => void; onBruitages: () => void; onRushes: () => void; onRaccord: (b?: BlocDTO) => void; secondes?: number;
}) {
  const [renomme, setRenomme] = useState(false);
  const { tableau, changer } = c, { plan } = p;
  const miens = blocsDe(tableau, plan.id, etape);
  const ouvert = miens.find((b) => b.id === bloc) ?? blocAOuvrir(miens, etats);
  // Une étape préparée compte comme une étape faite : image, vidéo et agrandissement se préparent en chaîne pour la nuit.
  const enRoute = (e: IdEtape) => blocsDe(tableau, plan.id, e).filter((b) => b.choisi || ["cours", "attente", "prepare"].includes(etats[b.id]?.etat)).at(-1);
  const image = enRoute("image");
  const video = p.video ? tableau.blocs.find((b) => b.plan === plan.id && b.choisi === p.video) : enRoute("video");
  const suiteAVoir = tableau.blocs.find((b) => b.plan === plan.id && b.colonne === "suite" && b.choisi && b.source && !b.raccord_vu);
  const nommer = (n: string) => { if (n.trim() && n.trim() !== plan.nom) changer((t) => modifierPlan(t, plan.id, { nom: n.trim() })); setRenomme(false); };
  const nomEtape = ETAPES.find((e) => e.id === etape)!.nom;

  const finition = (
    <ul className="st-lignes" aria-label="Ce qu'on peut faire de cette vidéo">
      {(["agrandir", "suite", "visages"] as const).filter(propose).map((id) => { const o = outil(id); return <Ligne key={id} nom={o.nom} aide={o.aide} geste="Préparer" inactif={!video} onClick={() => onAjouter(o, video, plan.id)} />; })}
      <Ligne nom="Bruitages" aide="Des sons calés sur l'action, posés au montage" geste="Chercher" inactif={!video} onClick={onBruitages} />
      {!video && <li className="st-note">Tout cela part de la vidéo du plan, qui n&apos;est pas encore là.</li>}
    </ul>
  );
  const depart = (texte: string, boutons: ReactNode) => <DroiteVide titre={nomEtape}><p>{texte}</p><div className="st-rang mt-3">{boutons}</div></DroiteVide>;
  const vide = etape === "image" ? depart("L'image clé montre le plan juste avant l'action. Tout le reste en part.", <>
    <Bouton variante="p" disabled={!propose("cle")} onClick={() => onAjouter(outil("cle"), undefined, plan.id)}>Décrire l&apos;image</Bouton>
    {propose("cle_krea") && <Bouton onClick={() => onAjouter(outil("cle_krea"), undefined, plan.id)}>Avec Krea 2</Bouton>}
    <Bouton onClick={onRushes}>Choisir dans les rushes</Bouton></>)
    : etape === "video" ? depart(image ? "La vidéo part de l'image clé de ce plan." : "La vidéo part d'une image clé : ce plan n'en a pas encore. Tu peux aussi la commencer sans.", <>
      <Bouton variante="p" disabled={!propose("video")} onClick={() => onAjouter(outil("video"), image, plan.id)}>Décrire la vidéo</Bouton>
      <Bouton onClick={onRushes}>Choisir dans les rushes</Bouton></>)
      : etape === "finition" ? <DroiteVide titre={nomEtape}>{finition}</DroiteVide>
        : depart(plan.ecarte ? "Ce plan est gardé de côté : le film ne le joue pas." : p.monte ? "Ce plan est au montage, à sa place dans le film." : p.video ? "Ce plan est prêt, mais pas encore au montage. L'ouvrir l'y ajoute." : "Ce plan rejoindra le montage quand sa vidéo sera prête.", <>
          <Bouton variante={p.video && !p.monte ? "p" : undefined} disabled={!p.video} onClick={onMontage}>{p.monte ? "Ouvrir le montage" : "Mettre au montage"}</Bouton>
          {suiteAVoir && <Bouton onClick={() => onRaccord(suiteAVoir)}>Raccord à voir</Bouton>}
          {p.video && !dernier && <Bouton onClick={() => onRaccord()}>Vérifier le raccord avec le plan suivant</Bouton>}
          <Bouton disabled={p.numero === 1} onClick={() => changer((t) => deplacerPlan(t, plan.id, p.numero - 2))}>Avancer</Bouton>
          <Bouton disabled={dernier} onClick={() => changer((t) => deplacerPlan(t, plan.id, p.numero))}>Reculer</Bouton>
          <Bouton onClick={() => changer((t) => modifierPlan(t, plan.id, { ecarte: !plan.ecarte }))}>{plan.ecarte ? "Remettre dans le film" : "Garder de côté"}</Bouton>
          <Bouton title="Les fichiers restent dans les rushes, et Annuler ramène le plan" onClick={() => changer((t) => retirerPlan(t, plan.id))}>Retirer ce plan</Bouton></>);

  return (
    // Sous « Dans le film » et une finition encore vide, la vue montre ce que le film jouera.
    <Poste key={ouvert?.id ?? etape} {...c} b={ouvert} bloc={ouvert} apercu={p.apercu} nom={`Plan ${p.numero}, ${plan.nom}`} onSuite={(b, o) => onAjouter(o, b)}
      titre={`Plan ${p.numero}, ${ouvert ? nomDuBloc(ouvert).toLowerCase() : nomEtape.toLowerCase()}`} panneau={ouvert ? etape === "finition" && finition : vide}
      legende={(f) => { const b = tableau.blocs.find((x) => x.plan === plan.id && x.fichiers.includes(f)); return b && `${nomDuBloc(b)}${secondes && f === p.video ? `, ${dureeLue(secondes)}` : ""}`; }}
      tete={<>
        {renomme ? <input aria-label="Nom du plan dans le film" autoFocus defaultValue={plan.nom} className={`${champ} w-full`} onFocus={(e) => e.target.select()} onBlur={(e) => nommer(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setRenomme(false); }} />
          : <h2>{plan.nom !== `Plan ${p.numero}` && <>Plan {p.numero}, </>}<button type="button" title="Renommer" translate="no" onClick={() => setRenomme(true)}>{plan.nom}</button></h2>}
        <div className="st-pas" role="tablist" aria-label="Étapes du plan">
          {ETAPES.map((e) => { const m = motDeLEtape(e.id, p, blocsDe(tableau, plan.id, e.id), etats); return (
            <button key={e.id} type="button" role="tab" aria-selected={e.id === etape} data-fait={m.fait || undefined} onClick={() => onEtape(e.id)}><b>{e.nom}</b><small>{m.mot}</small></button>); })}
        </div>
        {miens.length > 1 && <div className="st-choix" role="radiogroup" aria-label="Versions de cette étape">
          {miens.map((b, i) => <button key={b.id} type="button" role="radio" aria-checked={b.id === ouvert?.id} onClick={() => onBloc(b.id)}>{nomDuBloc(b)}{miens.filter((x) => nomDuBloc(x) === nomDuBloc(b)).length > 1 ? ` ${i + 1}` : ""}, {etats[b.id]?.libelle.toLowerCase()}</button>)}
        </div>}
      </>}
      pied={<label className="st-dit"><span>Texte dit</span>
        <textarea rows={1} value={plan.texte ?? ""} placeholder="Aucune parole dans ce plan" className={champ} onChange={(e) => changer((t) => modifierPlan(t, plan.id, { texte: e.target.value }), true)} /></label>} />
  );
}

/** Un personnage, un décor ou un accessoire : la même place qu'un plan, sans les étapes. */
export function Planche({ e, onRetire, ...c }: Contexte & { e: EntreeBibliothequeDTO; onRetire: () => void }) {
  const genres = (Object.keys(GENRES) as EntreeBibliothequeDTO["genre"][]).filter((g) => g !== e.genre);
  return (
    <Poste key={e.id} {...c} b={e} nom={e.nom || GENRES[e.genre].titre} legende={() => GENRES[e.genre].titre} titre={GENRES[e.genre].titre} onSuite={() => undefined} onRetire={onRetire}
      tete={<h2 translate="no">{e.nom || "Sans nom"}</h2>}
      entete={<div className="st-nom"><input aria-label="Nom" value={e.nom} onChange={(x) => c.changer((t) => modifierFiche(t, e.id, { nom: x.target.value }), true)} className={`${champ} w-full`} />
        <div className="st-rang">{genres.map((g) => <button key={g} type="button" className="st-lien" onClick={() => c.changer((t) => modifierFiche(t, e.id, { genre: g }))}>Ranger dans les {GENRES[g].pluriel}</button>)}</div></div>} />
  );
}
