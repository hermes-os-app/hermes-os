"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createPortal } from "react-dom";
import { Bouton, Segment } from "@/components/braise";
import { CenterBoundary } from "@/components/center-boundary";
import { useStudioNight, useStudioState, useStudioTemplates } from "@/hooks/use-api";
import { runtimeServicesClient } from "@/services/runtime-services-client";
import { studioClient, type BlocDTO, type FicheRendueDTO, type RecetteDTO, type RushDTO, type TableauDTO } from "@/services/api/studio";
import { Carte } from "./carte";
import { CatalogueStudio, OuvrirCatalogue } from "./catalogue";
import { champ, Erreur } from "./champs";
import { Conversation } from "./chat";
import { Decliner } from "./declinaison";
import { Decortiqueur } from "./decortiqueur";
import { Dialogue } from "./dialogue";
import { Etabli, Planche } from "./etabli";
import { Bande } from "./bande";
import { Bibliotheque, type Ouvert } from "./fiche";
import { blocAOuvrir, blocsDe, etapeDuBloc, etapeUtile, phraseDuFilm, plansDuFilm, type IdEtape } from "./film-logique";
import { Films, nomDuFilm } from "./films";
import { FileNoeud } from "./file";
import { FICHE_VIDE, minutesHabituelles, poser, useCarnet, type Fiche, type PlanPrepare } from "./formulaire";
import { Ecran, useLecture } from "./lecteur";
import { Liste } from "./liste";
import { Montage } from "./montage";
import { MONTAGE_VIDE, poserNarration, suivreCanevas } from "./montage-logique";
import { Narration } from "./narration";
import { DroiteVide, type Contexte } from "./panneau";
import { GestionProjets, useProjetCourant, useProjetDisparu } from "./projets";
import { Publier } from "./publication";
import { ResumeDeNuit } from "./reveil";
import { Rushes, type Cible } from "./rushes";
import {
  ajouterBloc, ajouterFiche, cleDeSource, decouper, deplacerPlan, ETAPE_DE, etatDe, filmDe, genreDuBloc, modifierBloc, modifierFiche, OUTILS, phrases, poserRush, suivreLeCatalogue, type Outil,
} from "./tableau";
import { useTableau } from "./use-tableau";
import { NouveauShort, ParcoursShort } from "./parcours-short";
import { Resultats } from "./resultats";
import "./studio.css";

type Onglet = "plans" | "perso" | "rushes" | "montage" | "publier";
/** Ce qui se fait sur le plan ouvert, et ce qui en commence un autre : deux questions, deux groupes du menu. */
// Lus à chaque affichage : `suivreLeCatalogue` refait la liste dès qu'il sait ce que ce PC peut rendre. Posés une fois pour toutes, ils gardaient
// celle d'avant, et « Première image clé » demandait un modèle absent (carte de 8 Go, 2026-12-29).
const commencer = () => OUTILS.filter((o) => o.id === "cle" || o.id === "cle_krea"), surLePlan = () => OUTILS.filter((o) => o.attend);
const rayons = () => OUTILS.filter((o) => ["personnage", "decor", "accessoire"].includes(o.id));

/** Les deux dernières secondes d'un plan, puis les premières de sa suite : le raccord tel qu'il passera. Un fichier déjà
 *  recollé contient les deux : on l'y joue autour de la jonction, qui tombe à la fin du clip d'origine. */
function Raccord({ avant, apres, onVu, onFermer }: { avant: string; apres: string; onVu?: () => void; onFermer: () => void }) {
  const colle = /_recolle(_suite)?(_\d+)?\.mp4$/.test(apres);
  const a = useRef<HTMLVideoElement>(null), b = useRef<HTMLVideoElement>(null);
  const [second, setSecond] = useState(colle);
  const jonction = () => Math.max(0, (a.current?.duration || 2));
  const jouer = () => {
    const x = a.current, y = b.current;
    if (colle) { if (x?.duration && y) { y.currentTime = Math.max(0, jonction() - 2); void y.play(); } return; }
    setSecond(false); y?.pause();
    if (x) { x.currentTime = Math.max(0, jonction() - 2); void x.play(); }
  };
  return (
    <Dialogue titre="Raccord" onFermer={onFermer} pied={<><Bouton onClick={jouer}>Rejouer</Bouton>{onVu && <Bouton variante="p" onClick={onVu}>Le raccord est bon</Bouton>}</>}>
      <div className="st-raccord-vue">
        <video ref={a} src={studioClient.apercuUrl(avant)} playsInline className={second ? "derriere" : ""} onLoadedMetadata={jouer}
          onEnded={() => { setSecond(true); const v = b.current; if (v) { v.currentTime = 0; void v.play(); } }} />
        <video ref={b} src={studioClient.apercuUrl(apres)} playsInline preload="auto" className={second ? "" : "derriere"}
          onTimeUpdate={(e) => { if (e.currentTarget.currentTime > (colle ? jonction() : 0) + 2.5) e.currentTarget.pause(); }} />
      </div>
      <p className="st-note mt-2">{colle ? "La jonction passe au milieu" : second ? "La suite" : "La fin du clip"}. Regarde la lumière et la position au changement.</p>
    </Dialogue>
  );
}

function VoirLeFilm({ plans, onFermer }: { plans: { nom: string; chemin: string }[]; onFermer: () => void }) {
  const m = useMemo(() => ({ ...MONTAGE_VIDE, plans: plans.map((p, i) => ({ cle: String(i), nom: p.nom, chemin: p.chemin, duree_s: 0, debut_s: 0, fin_s: 0, fondu_s: 0 })) }), [plans]);
  const [durees, setDurees] = useState<Record<string, number> | null>(null);
  useEffect(() => { void studioClient.dureesMontage(plans.map((p) => p.chemin)).then((r) => setDurees(r.durees)); }, [plans]);
  const avec = useMemo(() => ({ ...m, plans: m.plans.map((p) => ({ ...p, duree_s: durees?.[p.chemin] ?? 0, fin_s: durees?.[p.chemin] ?? 0 })).filter((p) => p.duree_s) }), [m, durees]);
  const l = useLecture(avec);
  const lance = useRef(false);
  useEffect(() => { if (durees && avec.plans.length && !lance.current) { lance.current = true; l.basculer(); } });
  return (
    <Dialogue titre="Le film tel qu'il est" onFermer={onFermer} pied={<Bouton variante="p" onClick={l.basculer}>{l.joue ? "Pause" : "Lire"}</Bouton>}>
      <div className="st-film"><Ecran l={l} /></div>
      <input type="range" aria-label="Position" min={0} max={l.total || 1} step={0.05} value={l.t} onChange={(e) => l.aller(Number(e.target.value))} className="w-full" />
      <p className="st-note">{avec.plans[l.index]?.nom ?? "Ouverture…"} · {l.t.toFixed(1).replace(".", ",")} s sur {l.total.toFixed(1).replace(".", ",")}</p>
    </Dialogue>
  );
}

/**
 * Le Studio : tes films, puis un film à la fois, rangé en établi (direction choisie par l'opérateur le 2026-12-30). À gauche tout ce que le
 * film contient, au centre ce qu'on regarde, à droite ses réglages, son avis et son fichier, en bas la bande des plans. « Monter » et
 * « Publier » sont les deux autres temps du travail. Elle remplace les cinq onglets du 2026-12-28 sans rien leur retirer : les réglages d'un
 * rush y demandaient trois gestes, et l'opérateur ne les avait pas trouvés.
 *
 * Chaque commande est une fonction qui existe côté serveur ; rien n'est simulé. Le Studio ne compose aucun graphe : il
 * remplit un workflow ComfyUI (`backend/studio/workflows/`), dont il dessine les réglages d'après `GET /studio/templates`.
 */
export function StudioCanevasView() {
  const qc = useQueryClient();
  const { data: catalogue, error } = useStudioTemplates();
  const workflows = useMemo(() => { const w = catalogue?.workflows ?? {}; suivreLeCatalogue(w); return w; }, [catalogue]);
  const { data: etat } = useStudioState();
  const { data: nuit } = useStudioNight();
  const [projet, setProjet] = useProjetCourant();
  const { tableau, pret, erreur, avis, changer, annuler, annulable } = useTableau(projet);
  const { valeur: prepares, ecrire: setPrepares, erreur: erreurSequence } = useCarnet<PlanPrepare[]>("sequence", []);
  // Sans film choisi, l'accueil. Les essais sans film s'ouvrent de là, comme un film.
  const [accueil, setAccueil] = useState(true);
  const [onglet, setOnglet] = useState<Onglet>("plans");
  const [choix, setChoix] = useState<{ plan: string; etape: IdEtape; bloc?: string } | null>(null);
  const [fiche, setFiche] = useState("");
  const [fenetre, setFenetre] = useState<"" | "texte" | "film" | "voix" | "decortiquer" | "decliner" | "short" | "resultats" | "file" | "carte" | "catalogue">("");
  const [departCatalogue, setDepartCatalogue] = useState<Parameters<typeof CatalogueStudio>[0]["depart"]>();
  const ouvrirCatalogue = useCallback((workflow: string, genre: "modele" | "lora") => { setDepartCatalogue({ workflow, genre }); setFenetre("catalogue"); }, []);
  const [depart, setDepart] = useState<"" | "bruitage">("");
  const [aCommencer, setACommencer] = useState<string | null>(null);
  // L'assistant et la fiche d'un personnage se partagent le volet : l'un ferme l'autre, l'assistant garde sa demande.
  const [assistant, setAssistant] = useState(false);
  const [brouillon, setBrouillon] = useState("");
  const [menu, setMenu] = useState(false);
  const boiteMenu = useRef<HTMLDivElement>(null);
  // Le menu couvre la liste et les étapes : Échap ou un clic à côté le ferme.
  useEffect(() => {
    if (!menu) return;
    const touche = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(false); };
    const dehors = (e: PointerEvent) => { if (!boiteMenu.current?.contains(e.target as Node)) setMenu(false); };
    document.addEventListener("keydown", touche); document.addEventListener("pointerdown", dehors);
    return () => { document.removeEventListener("keydown", touche); document.removeEventListener("pointerdown", dehors); };
  }, [menu]);
  const [raccord, setRaccord] = useState<{ avant: string; apres: string; bloc?: string } | null>(null);
  const [gardes, setGardes] = useState<string[]>([]);
  const [texte, setTexte] = useState("");
  const [maintenant, setMaintenant] = useState(() => Date.now() / 1000);
  // Le projet d'un Short vient d'être créé : son texte attend que le tableau vide soit chargé.
  const aRemplir = useRef<{ projet: string; f: (t: TableauDTO) => TableauDTO } | null>(null);
  useEffect(() => {
    const a = aRemplir.current;
    if (!a || !pret || projet !== a.projet) return;
    aRemplir.current = null;
    changer(a.f);
  }, [pret, projet, changer]);
  useProjetDisparu(projet, setProjet);
  const ouvrirProjet = useCallback((p: string) => { setProjet(p); setAccueil(false); }, [setProjet]);
  // La palette Ctrl+K et le projet retenu par ce navigateur ouvrent aussi un film.
  useEffect(() => { setAccueil(!projet); setChoix(null); setFiche(""); setOnglet("plans"); setGardes([]); setBrouillon(""); }, [projet]);
  // Les vignettes d'un projet se préparent en l'ouvrant : à la demande, les 74 de Prométhée prenaient 6 s (audit C5).
  useEffect(() => { if (pret) void studioClient.preparerVignettes(projet).catch(() => {}); }, [pret, projet]);
  // L'avancement se relit toutes les dix secondes, et seulement pendant un rendu.
  useEffect(() => { if (!nuit?.en_cours) return; const t = setInterval(() => setMaintenant(Date.now() / 1000), 10000); return () => clearInterval(t); }, [nuit?.en_cours]);

  const demarrer = useMutation({
    mutationFn: () => runtimeServicesClient.action("comfyui", "start"),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["studio"] }); },
  });
  const ranger = useMutation({
    mutationFn: () => studioClient.rangerTableau(projet),
    onSuccess: (r) => { if (r.success && r.tableau) qc.setQueryData(["studio", "tableau", projet || "-"], r.tableau); },
  });

  const file = useMemo(() => nuit?.rapport?.plans ?? [], [nuit]);
  // Un plan qui finit laisse un fichier que seul le serveur connaît : relire le tableau à chaque changement d'état.
  const signature = file.map((p) => `${p.identifiant}:${p.etat}`).join("|");
  const derniere = useRef(signature);
  useEffect(() => {
    if (derniere.current === signature) return;
    derniere.current = signature;
    void qc.invalidateQueries({ queryKey: ["studio", "tableau"] });
    void qc.invalidateQueries({ queryKey: ["studio", "outputs"] });
  }, [signature, qc]);

  const habituel = useCallback((w: string) => (workflows[w] ? minutesHabituelles(workflows[w]) : 10), [workflows]);
  const etatDuBloc = useCallback((b: FicheRendueDTO) => etatDe(b, file, prepares, habituel, maintenant), [file, prepares, habituel, maintenant]);
  const etats = useMemo(() => Object.fromEntries(tableau.blocs.map((b) => [b.id, etatDuBloc(b)])), [tableau.blocs, etatDuBloc]);
  const pris = [...prepares.map((p) => p.identifiant), ...file.map((p) => p.identifiant), ...[...tableau.blocs, ...tableau.bibliotheque].flatMap((b) => b.rendus)];
  const film = useMemo(() => filmDe(tableau), [tableau]);
  const plans = useMemo(() => plansDuFilm(tableau, etats), [tableau, etats]);
  const chemins = film.map((f) => f.chemin);
  const { data: durees } = useQuery({ queryKey: ["studio", "durees", chemins], enabled: chemins.length > 0, staleTime: Infinity, queryFn: () => studioClient.dureesMontage(chemins).then((r) => r.durees) });
  // Sans geste, le plan qui demande quelque chose : il travaille, il a échoué, ou il lui manque sa vidéo.
  const plan = plans.find((p) => p.plan.id === choix?.plan) ?? plans.find((p) => p.cours) ?? plans.find((p) => p.echec) ?? plans.find((p) => !p.video && !p.plan.ecarte) ?? plans[0];
  const etape = plan && choix?.plan === plan.plan.id ? choix.etape : plan ? etapeUtile(tableau, plan) : "image";
  const duPlan = plan ? blocsDe(tableau, plan.plan.id, etape) : [];
  const choisi = duPlan.find((b) => b.id === choix?.bloc) ?? blocAOuvrir(duPlan, etats);
  const ouvert: Ouvert | null = fiche ? { genre: "fiche", id: fiche } : choisi && onglet === "plans" ? { genre: "bloc", id: choisi.id } : null;

  const montrer = (o: Ouvert, t: TableauDTO = tableau) => {
    setAssistant(false); setFenetre("");
    if (o.genre === "fiche") { setFiche(o.id); setOnglet("perso"); return; }
    const b = t.blocs.find((x) => x.id === o.id);
    if (b) { setFiche(""); setOnglet("plans"); setChoix({ plan: b.plan, etape: etapeDuBloc(b), bloc: b.id }); }
  };
  /** Ouvrir ce qu'on vient de créer : le tableau de cet écran ne le contient pas encore. */
  const montrerNeuf = (id: string) => { const t = qc.getQueryData<TableauDTO>(["studio", "tableau", projet || "-"]); if (t) montrer({ genre: "bloc", id }, t); };
  const choisirPlan = (id: string) => {
    const p = plans.find((x) => x.plan.id === id);
    // On compare souvent la même étape d'un plan à l'autre : elle reste ouverte tant que l'autre plan l'a aussi.
    if (p) setChoix({ plan: id, etape: etape === "film" || blocsDe(tableau, id, etape).length ? etape : etapeUtile(tableau, p) });
  };

  const ouvrirBloc = (b: Pick<BlocDTO, "id">) => montrer({ genre: "bloc", id: b.id });
  const ajouter = (outil: Outil, depuis?: BlocDTO, dans?: string) => {
    let id = "";
    if (outil.colonne === "personnage" || outil.colonne === "decor" || outil.colonne === "accessoire") {
      const genre = outil.colonne;
      changer((t) => { const [apres, e] = ajouterFiche(t, genre); id = e.id; return apres; });
      if (id) montrer({ genre: "fiche", id });
      return;
    }
    // L'outil part de ce qui est ouvert s'il en accepte le genre ; une image clé commence toujours un plan.
    const source = depuis ?? (outil.attend && choisi && genreDuBloc(choisi) === outil.attend ? choisi : undefined);
    changer((t) => { const [apres, b] = ajouterBloc(t, outil, source, dans); id = b.id; return apres; });
    if (id) montrerNeuf(id);
  };
  /** Un rush envoyé vers un réglage devient un bloc, déjà rempli, sur le plan d'où il vient : chaque envoi ouvrait un plan de plus. */
  const envoyer = (workflow: string, cle: string, valeur: string) => {
    const w = workflows[workflow];
    if (!w?.etape) return;
    const colonne = (["video", "image", "finition"] as const).find((c) => ETAPE_DE[c].includes(w.etape!))!;
    let id = "";
    changer((t) => {
      const origine = t.blocs.find((x) => x.fichiers.includes(valeur));
      const outil = { id: "", nom: "", aide: "", workflow, colonne: cle === "suite" ? "suite" as const : colonne };
      const lien = cleDeSource(outil, w);
      // Son étape d'origine le montre encore : la nouvelle la suit, et changer d'essai là-bas la mettra à jour.
      const suit = origine?.choisi === valeur && lien?.[0] === cle;
      const [apres, b] = ajouterBloc(t, suit ? { ...outil, attend: lien[1] } : outil, suit ? origine : undefined, origine?.plan);
      id = b.id;
      if (b.source) return apres;
      return modifierBloc(apres, id, { fiche: { ...b.fiche, parametres: poser(w, b.fiche, cle, valeur).parametres } });
    });
    if (id) montrerNeuf(id);
  };
  /** Une étape neuve qui porte ces réglages : une planche pour Krea 2, sinon une étape sur un plan de plus. */
  const etapeNeuve = (t: TableauDTO, workflow: string, fiche: Fiche, rendus: string[] = []): [TableauDTO, Ouvert] => {
    const etapeDe = workflows[workflow]?.etape;
    if (workflow === "krea2_image") { const [apres, e] = ajouterFiche(t, "personnage"); return [modifierFiche(apres, e.id, { fiche, rendus }), { genre: "fiche", id: e.id }]; }
    const colonne = fiche.parametres.suite ? "suite" as const : (["video", "image", "finition"] as const).find((c) => etapeDe && ETAPE_DE[c].includes(etapeDe)) ?? "image";
    const [apres, b] = ajouterBloc(t, { id: "", nom: "", aide: "", workflow, colonne });
    return [modifierBloc(apres, b.id, { fiche, rendus }), { genre: "bloc", id: b.id }];
  };
  const reprendre = (r: RecetteDTO) => {
    const { prefixe: _prefixe, ...parametres } = r.parametres;
    let cible: Ouvert | null = null;
    changer((t) => { const [apres, o] = etapeNeuve(t, r.workflow, { ...FICHE_VIDE, consigne: r.consigne, parametres }); cible = o; return apres; });
    if (cible) { const c = cible as Ouvert; if (c.genre === "bloc") montrerNeuf(c.id); else montrer(c); }
  };
  const porteur = (t: TableauDTO, f: string) => ({ b: t.blocs.find((x) => x.fichiers.includes(f)), e: t.bibliotheque.find((x) => x.fichiers.includes(f)) });
  /** Un rush relancé avec ses réglages : le nouvel essai se range à côté de lui, dans l'étape qui le porte. */
  const refait = (f: RushDTO, workflow: string, fiche: Fiche, ids: string[]) => changer((t) => {
    const { b, e } = porteur(t, f.absolu);
    if (b) return modifierBloc(t, b.id, { workflow, fiche, rendus: [...b.rendus, ...ids] });
    if (e) return modifierFiche(t, e.id, { workflow, fiche, rendus: [...e.rendus, ...ids] });
    return etapeNeuve(t, workflow, fiche, ids)[0];
  }, true);
  const ouvrirDans = (f: RushDTO) => { const { b, e } = porteur(tableau, f.absolu); return b ? () => { ouvrirBloc(b); } : e ? () => montrer({ genre: "fiche", id: e.id }) : undefined; };
  const poserRushes = (rushes: RushDTO[], c: Cible) => {
    changer((t) => rushes.reduce((x, f) => (c.genre === "plan" ? poserRush(x, f, c.plan, c.colonne)
      : ajouterFiche(x, c.genre, [f.absolu], f.chemin.split(/[\\/]/).pop()!.replace(/\.[^.]+$/, "").replace(/_/g, " "))[0]), t));
  };
  /** Revenir d'un plan préparé à sa fiche ; un plan préparé hors du film y entre. */
  const modifierPrepare = (p: PlanPrepare) => {
    setPrepares((x) => x.filter((y) => y.identifiant !== p.identifiant));
    const b = tableau.blocs.find((x) => x.rendus.includes(p.identifiant)), e = tableau.bibliotheque.find((x) => x.rendus.includes(p.identifiant));
    if (b) ouvrirBloc(b);
    else if (e) montrer({ genre: "fiche", id: e.id });
    else reprendre({ identifiant: p.identifiant, workflow: p.workflow, consigne: p.consigne, parametres: p.parametres, jeton: "", duree_s: 0 });
  };
  const ouvrirMontage = (sur: "" | "bruitage" = "") => { setDepart(sur); setFenetre(""); setOnglet("montage"); };
  const voirRaccord = (b?: BlocDTO) => {
    if (b) { setRaccord({ avant: tableau.blocs.find((x) => x.id === b.source)?.choisi ?? "", apres: b.choisi, bloc: b.id }); return; }
    const i = film.findIndex((f) => f.plan.id === plan?.plan.id);
    if (film[i + 1]) setRaccord({ avant: film[i].chemin, apres: film[i + 1].chemin });
  };

  const enCours = file.find((p) => p.etat === "en_cours");
  const blocEnCours = enCours && tableau.blocs.find((b) => b.rendus.includes(enCours.identifiant));
  const etatEnCours = blocEnCours && etats[blocEnCours.id];
  const nomEnCours = enCours && (blocEnCours ? `${tableau.plans.find((p) => p.id === blocEnCours.plan)?.nom}, ${etatEnCours?.libelle}` : enCours.identifiant);
  const nFile = prepares.length + file.filter((p) => ["en_cours", "en_attente"].includes(p.etat)).length;
  const erreurHaut = (error as Error | null)?.message || erreur || avis || erreurSequence?.message || (ranger.data && !ranger.data.success ? ranger.data.error : ranger.error?.message);

  const phrase = phraseDuFilm(plans, file.filter((p) => p.etat === "en_attente").length);
  const total = film.reduce((n, f) => n + (durees?.[f.chemin] ?? 0), 0);
  const comfy = { arrete: etat !== undefined && !etat.joignable, demarrer: () => demarrer.mutate(), enCours: Boolean(nuit?.en_cours) };
  const demander = (d: string) => { setBrouillon(d); setAssistant(true); };
  const contexte: Contexte = { tableau, changer, projet, workflows, etatDuBloc, pris, comfy, gardes, setGardes, onAjouterPlans: (p) => setPrepares((x) => [...x, ...p]), onDemander: demander };
  const planche = tableau.bibliotheque.find((e) => e.id === fiche);
  const fabrique = onglet === "plans" || onglet === "perso" || onglet === "rushes";
  const aller = (o: Onglet) => { setOnglet(o); setDepart(""); if (o !== "perso") setFiche(""); };
  const demarre = etat && !etat.joignable && (etat.demarre || demarrer.isPending);
  // Un seul bouton pour la file, la carte et ComfyUI ; il dit ce qui se passe sans l'ouvrir.
  const boutonFile = (
    <Bouton className="st-bouton-file" onClick={() => setFenetre("file")}>
      File{nFile ? ` · ${nFile}` : ""} : <span role="status">{enCours ? `${nomEnCours}` : demarre ? "ComfyUI démarre" : comfy.arrete ? "ComfyUI est arrêté" : nFile ? "rien en cours" : "vide"}</span>
      {enCours && <i aria-hidden><b style={{ width: `${Math.round((etatEnCours?.part ?? 0.5) * 100)}%` }} /></i>}
    </Bouton>
  );
  const ongletsFile = <div className="st-rang mb-3">
    <Segment label="File ou carte" valeur={fenetre === "carte" ? "carte" : "file"} onChange={(v) => setFenetre(v)} options={[{ id: "file", label: "File" }, { id: "carte", label: "Carte graphique" }]} />
    {demarre ? <p role="status">ComfyUI démarre, une à deux minutes…</p>
      : comfy.arrete ? <p>ComfyUI est arrêté <Bouton petit disabled={demarrer.isPending} onClick={() => demarrer.mutate()}>Démarrer</Bouton></p> : null}
  </div>;
  const du = (f: () => void) => () => { setMenu(false); f(); };
  const entree = (nom: string, aide: string, f: () => void, cle = nom) => <button key={cle} type="button" role="menuitem" onClick={du(f)}>{nom}<small>{aide}</small></button>;
  const bandeau = (erreurHaut || ranger.data?.success) && (
    <div className="st-avis">{erreurHaut ? <Erreur texte={erreurHaut} /> : <p role="status">{ranger.data?.ajoutes ? `${ranger.data.ajoutes} rendu${ranger.data.ajoutes > 1 ? "s" : ""} placé${ranger.data.ajoutes > 1 ? "s" : ""}.` : "Tout ce qui a une recette est déjà placé. Les autres fichiers se posent depuis les rushes."}</p>}</div>
  );

  return (
    <OuvrirCatalogue.Provider value={ouvrirCatalogue}><div className={`st-racine st-studio ${!accueil && fabrique ? "plein" : ""}`}>
      <ResumeDeNuit onProjet={ouvrirProjet} />
      {accueil ? <>{bandeau}<Films outils={<><Bouton onClick={() => { setDepartCatalogue(undefined); setFenetre("catalogue"); }}>Modèles et LoRA</Bouton>{boutonFile}</>} onOuvrir={ouvrirProjet} onTexte={setACommencer} onResultats={() => setFenetre("resultats")} /></> : <>
        <header className="st-tete film">
          <div className="st-rang">
            <div className="st-ajouter" ref={boiteMenu}>
              <Bouton aria-expanded={menu} disabled={!pret} onClick={() => setMenu((m) => !m)}>Nouveau</Bouton>
              {menu && (
                <div className="st-menu" role="menu" aria-label="Nouveau">
                  <p>Un plan de plus</p>
                  {commencer().map((o) => entree(o.nom, o.aide, () => ajouter(o), o.id))}
                  {entree("Partir d'un texte", "Chaque phrase devient un plan", () => setFenetre("texte"))}
                  {entree("Ranger les rendus existants", "Place dans le film les rendus du projet qui n'y sont pas", () => ranger.mutate())}
                  <p>{plan ? `Sur le plan ${plan.numero}` : "Une étape"}</p>
                  {surLePlan().map((o) => entree(o.nom, o.aide, () => ajouter(o), o.id))}
                  <p>Pour tout le film</p>
                  {rayons().map((o) => entree(o.nom, o.aide, () => ajouter(o), o.id))}
                  {entree("Modèles et LoRA", "Chercher et recevoir ce que les étapes savent charger", () => { setDepartCatalogue(undefined); setFenetre("catalogue"); })}
                  {entree("Voix off", "La voix de la chaîne, plan par plan", () => setFenetre("voix"))}
                  {entree("Décliner le film", "Une autre langue, ou 9:16, 16:9, carré", () => setFenetre("decliner"))}
                  {entree("Décortiquer une vidéo", "Plans, caméra, action, tailles d'une référence", () => setFenetre("decortiquer"))}
                  {entree("Nouveau Short", "Du texte au montage, étape par étape", () => setFenetre("short"))}
                </div>
              )}
            </div>
            <div className="st-titre">
              <div className="st-rang"><button type="button" className="st-lien" onClick={() => { setAccueil(true); setProjet(""); }}>Tes films</button><h1 translate="no">{projet ? nomDuFilm(projet) : "Essais sans film"}</h1>{projet && <GestionProjets choisi={projet} onChoisir={ouvrirProjet} sansCreer />}</div>
              <p>{phrase.mal && <><em className="mal">{phrase.mal}</em> </>}{phrase.vif && !phrase.suite?.includes(" sur ") && <><em>{phrase.vif}</em> </>}{phrase.suite}{phrase.vif && phrase.suite?.includes(" sur ") && <> <em>{phrase.vif}</em></>}</p>
            </div>
          </div>
          <div className="st-modes" role="tablist" aria-label="Le film">
            {([["plans", "Fabriquer", fabrique], ["montage", "Monter", onglet === "montage"], ["publier", "Publier", onglet === "publier"]] as const).map(([id, nom, la]) => (
              <button key={id} type="button" role="tab" aria-selected={la} onClick={() => aller(id)}>{nom}</button>))}
          </div>
          <div className="st-rang droite">
            {annulable && onglet !== "montage" && <Bouton onClick={annuler}>Annuler</Bouton>}
            <Bouton aria-pressed={assistant} disabled={!pret} onClick={() => setAssistant((x) => !x)}>Demander</Bouton>
            {boutonFile}
          </div>
        </header>
        {bandeau}

        {/* Un onglet qui tombe ne ferme plus tout le film (2026-12-29). */}
        <CenterBoundary viewKey={onglet === "plans" ? `${plan?.plan.id}:${etape}` : `${onglet}:${fiche}`} onglet>
        {fabrique && <>
          {onglet === "plans" && tableau.parcours && tableau.plans.length ? (
            <ParcoursShort key={projet} tableau={tableau} projet={projet} changer={changer} onAller={(ou) => (ou === "montage" ? ouvrirMontage() : ou === "publier" ? setOnglet("publier") : ou === "biblio" ? setOnglet("perso") : setFenetre(ou))}
              onOuvrir={(f) => { const b = tableau.blocs.find((x) => x.choisi === f); if (b) ouvrirBloc(b); }} />
          ) : null}
          <div className="st-etabli">
            <Liste plans={plans} bibliotheque={tableau.bibliotheque} etatDe={etatDuBloc} gardes={gardes.length} ouvert={onglet === "rushes" ? "rushes" : onglet === "perso" ? (planche ? `fiche:${planche.id}` : "biblio") : `plan:${plan?.plan.id ?? ""}`}
              onPlan={(id) => { aller("plans"); choisirPlan(id); }} onFiche={(id) => montrer({ genre: "fiche", id })} onTout={() => { setFiche(""); aller("perso"); }} onRushes={() => aller("rushes")}
              onAjouter={(g) => { const o = g === "plan" ? commencer()[0] : OUTILS.find((x) => x.id === g); if (o) ajouter(o); else changer((t) => ajouterBloc(t, { id: "", nom: "", aide: "", workflow: "h3_image_cle", colonne: "image" })[0]); }} />
            {onglet === "plans" ? (plan
              ? <Etabli key={plan.plan.id} {...contexte} p={plan} dernier={plan.numero === plans.length} etape={etape} bloc={choix?.bloc} onEtape={(e) => setChoix({ plan: plan.plan.id, etape: e })} onBloc={(id) => setChoix({ plan: plan.plan.id, etape, bloc: id })}
                etats={etats} secondes={durees?.[plan.video]} onAjouter={ajouter} onMontage={() => ouvrirMontage()} onBruitages={() => ouvrirMontage("bruitage")} onRushes={() => aller("rushes")} onRaccord={voirRaccord} />
              : <><section className="st-centre" aria-label="Film vide">{pret && (
                <div className="st-vide">
                  <h2>Aucun plan pour l&apos;instant</h2>
                  <p>Colle ton texte : chaque phrase devient un plan. Ou commence par une image.</p>
                  <div><Bouton variante="p" onClick={() => setFenetre("texte")}>Partir d&apos;un texte</Bouton>{commencer()[0] && <Bouton onClick={() => ajouter(commencer()[0])}>Première image clé</Bouton>}<Bouton onClick={() => ranger.mutate()}>Ranger les rendus existants</Bouton><Bouton onClick={() => aller("rushes")}>Choisir dans les rushes</Bouton></div>
                </div>)}</section><DroiteVide>Les réglages du plan ouvert se tiennent ici.</DroiteVide></>)
              : onglet === "rushes" ? <Rushes contexte={contexte} onRetour={plan ? () => aller("plans") : undefined} onEnvoyer={envoyer} onReprendre={reprendre} onRefait={refait} onPoser={poserRushes} onOuvrirDans={ouvrirDans} />
                : planche ? <Planche key={planche.id} {...contexte} e={planche} onRetire={() => setFiche("")} />
                  : <><section className="st-centre defile" aria-label="Personnages et décors"><Bibliotheque entrees={tableau.bibliotheque} choisi={null} etatDe={etatDuBloc} onOuvrir={(id) => montrer({ genre: "fiche", id })} onNouveau={(g) => ajouter(OUTILS.find((o) => o.id === g)!)} /></section>
                    <DroiteVide titre="Aucune planche ouverte">Clique un personnage, un décor ou un accessoire : ses réglages, son avis et son fichier s&apos;ouvrent ici.</DroiteVide></>}
            {plans.length > 0 && <Bande plans={plans} choisi={onglet === "plans" ? plan?.plan.id ?? "" : ""} secondes={durees ?? {}} total={total} onChoisir={(id) => { aller("plans"); choisirPlan(id); }} onDeplacer={(id, vers) => changer((t) => deplacerPlan(t, id, vers))} onVoir={() => setFenetre("film")} />}
          </div>
        </>}
        {onglet === "montage" && <Montage key={depart} depart={depart} tableau={tableau} changer={changer} annuler={annuler} annulable={annulable} projet={projet} gardes={gardes} setGardes={setGardes} />}
        {onglet === "publier" && <Publier projet={projet} onDecliner={() => setFenetre("decliner")} onMontage={() => ouvrirMontage()} onResultats={() => setFenetre("resultats")} />}
        </CenterBoundary>

        {/* Hors de la page : l'animation d'entrée des vues garde un `filter`, et un élément fixe y défilerait avec elle. */}
        {assistant && createPortal(<div className="st-racine st-volet">
          <Conversation key={projet} projet={projet} tableau={tableau} changer={changer} workflows={workflows} etatDuBloc={etatDuBloc} pris={pris} bloc={ouvert?.id ?? ""} comfyArrete={comfy.arrete}
            brouillon={brouillon} setBrouillon={setBrouillon} onFermer={() => setAssistant(false)}
            onOuvrir={(id) => montrer({ genre: tableau.blocs.some((b) => b.id === id) ? "bloc" : "fiche", id })} />
        </div>, document.body)}
      </>}

      {fenetre === "catalogue" && <Dialogue titre="Modèles et LoRA" large onFermer={() => setFenetre("")}><CatalogueStudio depart={departCatalogue} /></Dialogue>}
      {fenetre === "file" && <Dialogue titre="File" large onFermer={() => setFenetre("")}>{ongletsFile}<FileNoeud plans={prepares} setPlans={setPrepares} workflows={workflows} onModifier={modifierPrepare} /></Dialogue>}
      {fenetre === "carte" && <Dialogue titre="Carte" large onFermer={() => setFenetre("")}>
        {ongletsFile}<Carte demarrer={demarrer} workflows={workflows} onTuile={choisi?.workflow === "h3_brouillon" ? (tuile) => { changer((t) => modifierBloc(t, choisi.id, { fiche: { ...choisi.fiche, parametres: { ...choisi.fiche.parametres, tuile } } })); setFenetre(""); } : undefined} />
      </Dialogue>}
      {fenetre === "texte" && (
        <Dialogue titre="Partir d'un texte" onFermer={() => setFenetre("")} pied={<Bouton variante="p" disabled={!phrases(texte).length} onClick={() => { changer((t) => decouper(t, texte)); setTexte(""); setFenetre(""); }}>Créer {phrases(texte).length || ""} plan{phrases(texte).length > 1 ? "s" : ""}</Bouton>}>
          <label className="st-label">Ton texte, tel qu&apos;il sera dit
            <textarea aria-label="Ton texte" rows={9} value={texte} onChange={(e) => setTexte(e.target.value)} placeholder="Orphée monta vers la lumière. À un pas de la sortie, il se retourna." className={`${champ} w-full`} /></label>
          <ol className="st-phrases">{phrases(texte).map((p, i) => <li key={`${i}-${p}`}>{p}</li>)}</ol>
          <p className="st-note">Chaque phrase devient un plan, avec son image clé à faire ; va à la ligne pour imposer une coupe. Le texte sert aussi de voix off au montage.</p>
        </Dialogue>
      )}
      {fenetre === "voix" && (
        <Dialogue titre="Voix off" onFermer={() => setFenetre("")}>
          <Narration initiales={tableau.plans.filter((p) => p.texte).map((p) => ({ id: p.id, texte: p.texte! }))}
            onNarre={(r, lignes) => changer((t) => ({ ...t, montage: poserNarration(suivreCanevas(t.montage ?? MONTAGE_VIDE, t, [], {}), r, lignes, t.plans.map((p) => p.id)) }))} />
        </Dialogue>
      )}
      {fenetre === "decortiquer" && (
        <Dialogue titre="Décortiquer une vidéo" large onFermer={() => setFenetre("")}>
          <Decortiqueur projet={projet} />
        </Dialogue>
      )}
      {fenetre === "film" && <VoirLeFilm plans={film.map((f) => ({ nom: f.plan.nom, chemin: f.chemin }))} onFermer={() => setFenetre("")} />}
      {fenetre === "decliner" && <Decliner tableau={tableau} projet={projet} changer={changer} onFermer={() => setFenetre("")} />}
      {(fenetre === "short" || aCommencer !== null) && <NouveauShort texte={aCommencer ?? ""} court={aCommencer === null} onFermer={() => { setFenetre(""); setACommencer(null); }}
        onCree={(p, f) => { aRemplir.current = { projet: p, f }; setFenetre(""); setACommencer(null); ouvrirProjet(p); }} />}
      {fenetre === "resultats" && <Resultats onFermer={() => setFenetre("")} />}
      {raccord && <Raccord avant={raccord.avant} apres={raccord.apres} onFermer={() => setRaccord(null)}
        onVu={raccord.bloc ? () => { const id = raccord.bloc!; changer((t) => modifierBloc(t, id, { raccord_vu: true })); setRaccord(null); } : undefined} />}
    </div></OuvrirCatalogue.Provider>
  );
}
