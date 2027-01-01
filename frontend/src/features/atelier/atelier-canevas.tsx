"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Etiquette, Segment } from "@/components/braise";
import { useProjects } from "@/hooks/use-api";
import { CLE_FACTORY, useFluxFactory, useTravailFactory, useTravauxFactory } from "@/hooks/use-factory";
import { usePreferences } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { pluriel } from "@/lib/noms";
import { factoryClient, type TravailFactory } from "@/services/client";
import { AttenteView } from "./attente-view";
import { estTravailEssai, rangerAttente } from "./blocage";
import { Canevas, type LienCanevas, type NoeudCanevas } from "./canevas";
import { ChantierView } from "./chantier-view";
import { CommandeView } from "./commande-view";
import { MontrerDuDoigt } from "./montrer";
import { nomRole, phraseClaire } from "./noms";
import { PiegesProposes } from "./pieges-view";
import { Repli, styles, Tableau } from "./pieces";
import { BilanCourt, Captures, ContinuerTravail, DiffCommentable } from "./pilotage";
import { ProgrammesView } from "./programmes-view";
import { RegistreView } from "./registre-view";
import { Programmations } from "./reglages-projet";
import { MettreEnLigne, SitesEnLigne } from "./mise-en-ligne";
import { WorkspaceView } from "./workspace-view";

const LIVRES = new Set(["COMPLETED", "WAITING_APPROVAL"]);

/** L'ancien onglet demandé (lien persisté, palette) devient le tableau à centrer. */
export const NOEUD_DE_VUE: Record<string, string> = {
  factory: "usine", commande: "entree", programmes: "projets", execution: "livraisons", workspace: "projets",
};

const LIENS: readonly LienCanevas[] = [
  ["decision", "usine", 1, "ton accord"],
  ["entree", "usine", 1, "ta demande"],
  ["usine", "vitrine", 1, "essai réel"],
  ["usine", "livraisons", 0, "terminé"],
  ["livraisons", "labo", 0, "leçons"],
  ["labo", "usine", 2, "règles adoptées"],
  ["entree", "projets", 0, "gros projets"],
];

/** Atelier : toute la Factory sur une page, en canevas (maquette validée le 2026-11-14), lisible aussi en liste. Les noms
 *  disent ce qu'on y fait : « Entrée », « L'usine », « Vitrine » et « Laboratoire » se devinaient mal (2026-12-23). */
export function AtelierCanevasView() {
  const { activeView, activeViewParam } = useCockpitStore();
  const flux = useFluxFactory();
  const travaux = useTravauxFactory(flux === "open");
  const projets = useProjects();
  const file = useQuery({ queryKey: [CLE_FACTORY, "file"], queryFn: factoryClient.fileFactory, refetchInterval: 15_000 });
  const liste = useMemo(() => travaux.data ?? [], [travaux.data]);
  const { aDecider, essais } = useMemo(() => rangerAttente(liste), [liste]);
  const enCours = liste.filter((t) => t.en_cours).length;
  const visibles = useVisibles(liste);
  const livres = visibles.filter((t) => LIVRES.has(t.statut)).length;
  const passes = visibles.filter((t) => t.statut === "COMPLETED" || t.statut === "FAILED" || t.statut === "CANCELLED").length;
  const attente = file.data?.length ?? 0;

  const [cible, setCible] = useState<{ id: string; n: number } | null>(null);
  const [sujet, setSujet] = useState<{ id: string; n: number } | null>(
    activeView === "factory" && activeViewParam?.startsWith("fact_") ? { id: activeViewParam, n: 0 } : null);
  const voir = (id: string) => { setSujet((x) => ({ id, n: (x?.n ?? 0) + 1 })); setCible((c) => ({ id: "usine", n: (c?.n ?? 0) + 1 })); };

  const noeuds: NoeudCanevas[] = [
    { id: "decision", titre: "T'attend", sous: essais.length ? `et ${pluriel(essais.length, "essai")} à ranger` : "tes décisions", couleur: "var(--hermes-alarm)", x: 80, y: 80, w: 560, h: 620,
      chiffre: { v: aDecider.length, l: "à décider", ton: aDecider.length ? "a" : undefined },
      contenu: travaux.isLoading ? <p className="text-corps text-hermes-muted">Lecture des travaux…</p> : <AttenteView travaux={liste} onVoir={voir} /> },
    { id: "entree", titre: "Nouveau travail", sous: "décris ce que tu veux", couleur: "var(--hermes-glacier)", x: 80, y: 420, w: 640, contenu: <CommandeView /> },
    { id: "usine", titre: "En cours", sous: "ce que la Factory fabrique", couleur: "var(--hermes-sodium)", x: 840, y: 80, w: 1180,
      chiffre: { v: enCours, l: "en cours", ton: enCours ? "v" : undefined }, contenu: <ChantierView ouvrir={sujet} /> },
    { id: "vitrine", titre: "Résultats", sous: "voir, comparer, fusionner", couleur: "var(--hermes-gold)", x: 2140, y: 80, w: 860,
      chiffre: { v: livres, l: livres > 1 ? "livrés" : "livré" }, contenu: <VitrineNoeud travaux={liste} /> },
    { id: "file", titre: "File d'attente", sous: "un travail à la fois", couleur: "var(--hermes-glacier)", x: 80, y: 1100, w: 560, h: 360,
      chiffre: { v: attente, l: "en attente" }, contenu: <div className="space-y-6"><FileNoeud /><Programmations /></div> },
    { id: "livraisons", titre: "Historique", sous: "les travaux passés et leurs preuves", couleur: "var(--hermes-arc)", x: 840, y: 1000, w: 1180,
      chiffre: { v: passes, l: passes > 1 ? "terminés" : "terminé" }, contenu: <RegistreView /> },
    { id: "labo", titre: "Apprentissage", sous: "ce que la Factory retient", couleur: "var(--hermes-gold)", x: 2140, y: 1000, w: 700, contenu: <LaboNoeud /> },
    { id: "projets", titre: "Projets", sous: "dossiers autorisés et gros projets", couleur: "var(--hermes-glacier)", x: 80, y: 1500, w: 1100,
      chiffre: { v: projets.data?.length ?? "…", l: (projets.data?.length ?? 0) > 1 ? "projets" : "projet" },
      contenu: <div className="space-y-8"><WorkspaceView /><Repli titre="Gros projets, découpés en étapes" ouvert={activeView === "programmes"}><ProgrammesView /></Repli></div> },
  ];
  return <Canevas noeuds={noeuds} liens={LIENS} focus={NOEUD_DE_VUE[activeView] ?? null} cible={cible} />;
}

/** Les travaux à montrer : sans ceux des bancs, sauf réglage contraire (le même que les menus de projets). */
function useVisibles(travaux: TravailFactory[]): TravailFactory[] {
  const montrer = usePreferences((p) => p.projetsEssai);
  return useMemo(() => (montrer ? travaux : travaux.filter((t) => !estTravailEssai(t))), [montrer, travaux]);
}

type Lentille = "apercu" | "diff" | "essai";

/** La vitrine d'un travail livré : son aperçu, son diff (dépôt existant) et ce que l'essai réel a mesuré. */
function VitrineNoeud({ travaux }: { travaux: TravailFactory[] }) {
  const visibles = useVisibles(travaux);
  const livres = useMemo(() => visibles.filter((t) => LIVRES.has(t.statut)).sort((a, b) => b.modifie_le - a.modifie_le), [visibles]);
  const caches = travaux.filter((t) => LIVRES.has(t.statut)).length - livres.length;
  const regler = usePreferences((p) => p.regler);
  const [tid, setTid] = useState<string>("");
  const [lentille, setLentille] = useState<Lentille>("apercu");
  useEffect(() => { if (livres[0] && !livres.some((x) => x.id === tid)) setTid(livres[0].id); }, [tid, livres]);
  const t = livres.find((x) => x.id === tid);
  const fiche = useTravailFactory(t?.id ?? null, true).data;
  const jumeau = livres.find((x) => x.id === fiche?.changements?.jumeau);
  if (!livres.length) {
    return (
      <div className="space-y-3">
        <p className="text-lu text-hermes-text">Aucun travail livré pour l&apos;instant.</p>
        <p className="text-corps text-hermes-muted">Ici, tu verras le résultat tourner, ce qui a changé, puis tu décideras de le fusionner.</p>
        {caches > 0 ? <Bouton petit variante="f" onClick={() => regler({ projetsEssai: true })}>Montrer {pluriel(caches, "essai de banc livré", "essais de banc livrés")}</Bouton> : null}
        <SitesEnLigne />
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <select aria-label="Travail affiché" className="b-champ min-w-0 flex-[1_1_240px]"
          value={tid} onChange={(e) => setTid(e.target.value)}>
          {livres.map((x) => <option key={x.id} value={x.id}>{x.titre} · {new Date(x.modifie_le * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "short" })}</option>)}
        </select>
        <Segment<Lentille> label="Ce que tu regardes" valeur={lentille} onChange={setLentille}
          options={[{ id: "apercu", label: "Aperçu" }, { id: "diff", label: "Changements" }, { id: "essai", label: "Essai réel" }]} />
      </div>
      {jumeau && (
        <p className="text-corps text-hermes-muted">Deux versions existent. <button type="button" className="text-hermes-sodium underline-offset-4 hover:underline" onClick={() => setTid(jumeau.id)}>Voir « {jumeau.titre} »</button></p>
      )}
      {t && lentille === "apercu" && <><Apercu travail={t} />{fiche && <><Captures t={fiche} /><BilanCourt t={fiche} /></>}<ContinuerTravail key={t.id} t={t} /><MettreEnLigne travail={t} /></>}
      <SitesEnLigne />
      {t && lentille === "diff" && <DiffFusion key={t.id} travail={t} />}
      {t && lentille === "essai" && <EssaiReel travail={t} />}
    </div>
  );
}

function Apercu({ travail }: { travail: TravailFactory }) {
  const etat = useQuery({ queryKey: [CLE_FACTORY, "apercu", travail.id], queryFn: () => factoryClient.etatApercu(travail.id), refetchInterval: 30_000 });
  const qc = useQueryClient();
  const demarrer = useMutation({
    mutationFn: () => factoryClient.demarrerApercu(travail.id),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "apercu", travail.id] }),
  });
  const arreter = useMutation({
    mutationFn: () => factoryClient.arreterApercu(travail.id),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "apercu", travail.id] }),
  });
  const cadre = useRef<HTMLIFrameElement>(null);
  const actif = etat.data?.actif;
  const url = actif ? (etat.data?.genre === "statique" ? factoryClient.urlApercuSite(travail.id) : factoryClient.urlApercuApp(travail.id)) : "";
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        {actif
          ? <><Etiquette>{etat.data?.genre === "statique" ? "Site en lecture seule" : "Application isolée, sans réseau. Arrêt après 15 minutes sans usage"}</Etiquette>
              <span className="sp flex-1" />
              <a className="inline-flex min-h-8 items-center text-corps text-hermes-sodium underline-offset-4 hover:underline" href={url} target="_blank" rel="noreferrer">Ouvrir à part</a>
              <Bouton petit variante="f" onClick={() => arreter.mutate()}>Arrêter</Bouton></>
          : <Bouton petit variante="p" disabled={demarrer.isPending} onClick={() => demarrer.mutate()}>
              {demarrer.isPending ? "Lancement…" : "Lancer l'aperçu"}</Bouton>}
      </div>
      {demarrer.data && !demarrer.data.ok ? <p role="status" className="text-corps text-hermes-alarm">{demarrer.data.raison}</p> : null}
      {actif ? <iframe ref={cadre} title={`Aperçu de ${travail.titre}`} src={url} sandbox="allow-scripts allow-forms allow-modals allow-popups allow-downloads"
        className="h-[460px] w-full rounded-lg border border-hermes-border bg-white" /> : null}
      {actif && etat.data?.genre !== "api" ? <MontrerDuDoigt travail={travail} cadre={cadre} /> : null}
    </div>
  );
}

function DiffFusion({ travail }: { travail: TravailFactory }) {
  const qc = useQueryClient();
  const diff = useQuery({ queryKey: [CLE_FACTORY, "diff", travail.id], queryFn: () => factoryClient.diffTravail(travail.id), retry: false });
  const [motif, setMotif] = useState("");
  const fusion = useMutation({ mutationFn: () => factoryClient.fusionner(travail.id), onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY] }) });
  const refus = useMutation({ mutationFn: () => factoryClient.refuserFusion(travail.id, motif), onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY] }) });
  if (diff.isError) return <p className="text-corps text-hermes-muted">Projet neuf : pas de branche à fusionner, le livrable est déjà dans son dossier.</p>;
  if (!diff.data) return <p className="text-corps text-hermes-muted">Lecture des changements…</p>;
  const d = diff.data;
  if (d.statut !== "ouvert") return <p className="text-corps text-hermes-muted">Branche close : {d.statut === "fusionne" ? "fusionnée" : "refusée"}.</p>;
  return (
    <div className="space-y-3">
      <p className="text-corps text-hermes-muted"><span title={`${d.branche} → ${d.vers} · base ${d.base}`}>{pluriel(d.fichiers.length, "fichier changé", "fichiers changés")}, à fusionner dans {d.vers}.</span></p>
      <Tableau nom="Fichiers changés">
        <thead><tr><th scope="col">Fichier</th><th scope="col" className={styles.n}>Lignes ajoutées</th><th scope="col" className={styles.n}>Lignes retirées</th></tr></thead>
        <tbody>
          {d.fichiers.map((f) => (
            <tr key={f.fichier}><th scope="row" className="b-mono break-all">{f.fichier}</th>
              <td className={`text-hermes-arc ${styles.n}`}>{f.ajouts ?? "binaire"}</td><td className={`text-hermes-alarm ${styles.n}`}>{f.retraits ?? "binaire"}</td></tr>
          ))}
        </tbody>
      </Tableau>
      <DiffCommentable t={travail} patch={d.patch} />
      {d.tronque ? <p className="text-petit text-hermes-gold">La suite est trop longue pour s&apos;afficher.</p> : null}
      <div className="flex flex-wrap items-center gap-2">
        <Bouton variante="p" disabled={fusion.isPending} onClick={() => fusion.mutate()}>Fusionner dans {d.vers}</Bouton>
        <input aria-label="Motif du refus" placeholder="Pourquoi tu refuses (retenu pour la suite)" value={motif} onChange={(e) => setMotif(e.target.value)}
          className="b-champ min-w-[200px] flex-1" />
        <Bouton variante="a" disabled={refus.isPending} onClick={() => refus.mutate()}>Refuser</Bouton>
      </div>
      {fusion.data ? <p role="status" className={`b-mono text-petit ${fusion.data.fusionne ? "text-hermes-arc" : "text-hermes-alarm"}`}>
        {fusion.data.fusionne ? `Fusionné (${fusion.data.commit?.slice(0, 10)}).` : fusion.data.raison}</p> : null}
    </div>
  );
}

function EssaiReel({ travail }: { travail: TravailFactory }) {
  const e = travail.changements?.essai_reel;
  if (!e) return <p className="text-corps text-hermes-muted">Pas d&apos;essai réel pour ce travail : il n&apos;y avait rien à lancer.</p>;
  return (
    <div className="space-y-2">
      <p className="text-lu">{e.resume}</p>
      {e.requetes?.length ? (
        <Tableau nom="Pages essayées">
          <thead><tr><th scope="col">Page</th><th scope="col">Méthode</th><th scope="col" className={styles.n}>Réponse</th></tr></thead>
          <tbody>
            {e.requetes.map((r) => (
              <tr key={`${r.methode} ${r.chemin}`}><th scope="row" className="b-mono">{r.chemin}</th><td className="text-hermes-muted">{r.methode}</td>
                <td className={`${styles.n} ${r.code !== null && r.code < 500 ? "text-hermes-arc" : "text-hermes-alarm"}`}>{r.code ?? "aucune"}</td></tr>
            ))}
          </tbody>
        </Tableau>
      ) : null}
    </div>
  );
}

/** Ce que la Factory propose de changer dans sa propre conduite, mesures à l'appui ; l'opérateur décide. */
const ORIGINE: Record<string, string> = { jarvis: "la voix", operateur: "toi", banc: "banc" };

/** H4 : un travail à la fois ; les suivants attendent ici, Jarvis d'abord, puis toi, puis les bancs. */
function FileNoeud() {
  const qc = useQueryClient();
  const file = useQuery({ queryKey: [CLE_FACTORY, "file"], queryFn: factoryClient.fileFactory, refetchInterval: 15_000 });
  const ranger = useMutation({ mutationFn: factoryClient.reordonnerFile, onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "file"] }) });
  const liste = file.data ?? [];
  if (!liste.length) return <p className="text-corps text-hermes-muted">Personne n&apos;attend. Le prochain travail partira tout de suite.</p>;
  const monter = (i: number) => {
    const ids = liste.map((e) => e.id);
    [ids[i - 1], ids[i]] = [ids[i], ids[i - 1]];
    ranger.mutate(ids);
  };
  return (
    <ol className="space-y-2">
      {liste.map((e, i) => (
        <li key={e.id} className="flex items-center gap-2 rounded-lg border border-hermes-border px-3 py-2">
          <span className="b-mono text-petit text-hermes-muted">{i + 1}</span>
          <span className="flex-1 text-corps">{e.titre}</span>
          <Etiquette>{ORIGINE[e.origine] ?? e.origine}</Etiquette>
          {i > 0 && liste[i - 1].origine === e.origine ? (
            <Bouton petit variante="f" onClick={() => monter(i)} aria-label={`Monter ${e.titre}`}>↑</Bouton>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

function LaboNoeud() {
  const qc = useQueryClient();
  const conduite = useQuery({ queryKey: [CLE_FACTORY, "conduite"], queryFn: factoryClient.conduite, refetchInterval: 60_000 });
  const appliquer = useMutation({ mutationFn: factoryClient.appliquerConduite, onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "conduite"] }) });
  const rejeter = useMutation({ mutationFn: factoryClient.rejeterConduite, onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "conduite"] }) });
  const props = (conduite.data?.propositions ?? []).filter((p) => p.etat === "en_attente");
  const lecons = useQuery({ queryKey: [CLE_FACTORY, "lecons"], queryFn: factoryClient.lecons, refetchInterval: 120_000 });
  const basculer = useMutation({
    mutationFn: ({ id, etat }: { id: string; etat: "active" | "archivee" }) => factoryClient.changerEtatLecon(id, etat),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "lecons"] }),
  });
  const [archives, setArchives] = useState(false);
  const amelio = useQuery({ queryKey: [CLE_FACTORY, "ameliorations"], queryFn: factoryClient.ameliorations, refetchInterval: 60_000 });
  const inval = () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "ameliorations"] });
  const interrupteur = useMutation({ mutationFn: factoryClient.basculerAmeliorations, onSettled: inval });
  const annulerEssai = useMutation({ mutationFn: factoryClient.annulerAmelioration, onSettled: inval });
  const enCours = (amelio.data?.essais ?? []).filter((e) => e.etat === "a_l_essai" || e.etat === "adopte");
  const visibles = (lecons.data ?? []).filter((l) => (l.etat === "archivee") === archives);
  const actif = amelio.data?.actif ?? false;
  return (
    <div className="space-y-7">
      <section className="space-y-3" aria-label="Réglages proposés">
        <h3 className="text-lu font-medium text-hermes-text-bright">Réglages proposés</h3>
        {!props.length ? <p className="text-corps text-hermes-muted">Rien à adopter pour l&apos;instant.</p> : (
          <ul className="space-y-3">
            {props.map((p) => (
              <li key={p.id} className="space-y-2 rounded-lg border border-hermes-border p-4">
                <p className="text-corps text-hermes-text-bright" title={p.chemin.join(" › ")}>{cheminClair(p.chemin)} : {String(p.actuel)} → {String(p.propose)}</p>
                <p className="text-corps text-hermes-muted">{phraseClaire(p.raison)}</p>
                <div className="flex gap-2">
                  <Bouton petit variante="p" onClick={() => appliquer.mutate(p.id)}>Adopter</Bouton>
                  <Bouton petit variante="f" onClick={() => rejeter.mutate(p.id)}>Écarter</Bouton>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <PiegesProposes />
      <section className="space-y-3" aria-label="Amélioration autonome">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 className="text-lu font-medium text-hermes-text-bright">Amélioration autonome</h3>
            <p className="text-corps text-hermes-muted">{actif ? "La Factory essaie seule de petits réglages, et te les montre ici." : "Éteinte : la Factory te propose, elle n'essaie rien seule."}</p>
          </div>
          <Bouton petit role="switch" aria-checked={actif} aria-label="Amélioration autonome" onClick={() => interrupteur.mutate(!actif)}>{actif ? "Éteindre" : "Allumer"}</Bouton>
        </div>
        {enCours.length ? (
          <ul className="space-y-2">
            {enCours.map((e) => (
              <li key={e.id} className="flex items-center gap-2 rounded-lg border border-hermes-border px-3 py-2">
                <span className="flex-1 text-corps">{cheminClair(e.cible.split("."))} : {String(e.avant)} → {String(e.apres)}</span>
                <Etiquette>{e.etat === "adopte" ? "choisi par la Factory" : "à l'essai"}</Etiquette>
                <Bouton petit variante="f" onClick={() => annulerEssai.mutate(e.id)}>Annuler</Bouton>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
      <section className="space-y-3" aria-label="Leçons">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-lu font-medium text-hermes-text-bright">{archives ? "Leçons archivées" : "Leçons retenues"}</h3>
          <Bouton petit variante="f" onClick={() => setArchives(!archives)}>{archives ? "Voir les leçons retenues" : "Voir les archives"}</Bouton>
        </div>
        {!visibles.length ? <p className="text-corps text-hermes-muted">Aucune leçon {archives ? "archivée" : "retenue"}.</p> : (
          <ul className="space-y-3">
            {visibles.map((l) => (
              <li key={l.id} className="space-y-2 rounded-lg border border-hermes-border p-4">
                <p className="text-corps text-hermes-text">{l.texte}</p>
                <p className="text-petit text-hermes-muted" title={l.id}>{nomRole(l.role)} · {l.portee} · {l.usages ? `servie ${pluriel(l.usages, "fois", "fois")}` : "jamais servie"}{l.raison_archive ? ` · ${l.raison_archive}` : ""}</p>
                <Bouton petit variante="f" onClick={() => basculer.mutate({ id: l.id, etat: archives ? "active" : "archivee" })}>
                  {archives ? "Reprendre" : "Archiver"}
                </Bouton>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/** « delais › FACTORY_BUILDER › max_s » → « Delais, construction, max s » : le chemin exact reste au survol. */
const cheminClair = (chemin: string[]) => {
  const t = chemin.map((c) => (/^[A-Z_]+$/.test(c) ? nomRole(c).toLowerCase() : c.replace(/_/g, " "))).join(", ");
  return t ? t[0].toUpperCase() + t.slice(1) : t;
};
