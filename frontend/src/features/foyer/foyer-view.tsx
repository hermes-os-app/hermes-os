"use client";

/** Foyer — le lieu 01, en nuée depuis le 2026-12-28 (maquette validée par l'opérateur ce jour-là).
 *
 *  Il observe, constate et oriente ; il ne configure rien. Une phrase dit la situation, un courant de points montre la journée
 *  (`nuee-journee.tsx`), un panneau dit le détail de ce qui est choisi, puis trois colonnes : ce qui t'attend, ce qui se
 *  reprend, l'état de la maison. Remplace le « pont de commandement » du 2026-11-15 : son grand cadran répétait la barre du
 *  haut, et son fil du jour montrait des identifiants.
 *
 *  Chaque chiffre vient d'une route réelle, et une donnée absente se dit « non mesuré ». L'ancien détail (travail, relecture,
 *  machine, cerveau) reste là, replié sous « État détaillé » : une panne ou un résultat contredit l'ouvre. */
import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Segment } from "@/components/braise";
import type { Forme } from "@/components/braise/essaim-formes";
import { GrainsPart } from "@/components/braise/grains-part";
import s from "@/components/braise/scene.module.css";
import { ouvrirNouvelle } from "@/components/palette-elements";
import { Fenetre } from "@/features/arsenal/choisir-role";
import {
  useAgents, useApprovals, useAttente, useBriefing, useCockpitOverview, useDisques, useResourcePouls,
  useRoutines, useSystemHealth, useSystemModelRoles,
} from "@/hooks/use-api";
import { useBanc } from "@/hooks/use-banc";
import { useCockpitStore } from "@/hooks/use-store";
import { quotidienClient } from "@/services/client";
import { recenserSante, libelleCouverture, repartirAgents } from "@/lib/cockpit/etats";
import { lirePression, LIBELLE_NIVEAU } from "@/lib/cockpit/pression";
import { activiteSignificative } from "@/lib/cockpit/activite";
import { FilmEnCours } from "./film-en-cours";
import { Decouverte } from "./decouverte";
import { Activites } from "./activites";
import { AToi } from "./a-toi";
import { Reprendre } from "./reprendre";
import { BilanSemaine, useBilan } from "./bilan-semaine";
import { NueeJournee, NueeSemaine } from "./nuee-journee";
import { FicheMaintenant, FicheMoment, type EnCeMoment } from "./panneau-journee";
import { composerJournee, touteLaJournee } from "./journee";
import { nomSousSysteme } from "@/features/garde/garde-noms";
import { AccueilInstallation } from "@/features/installation/accueil-installation";
import { AvisMisesAJour } from "@/features/system/mises-a-jour";
import { nomModele, pluriel } from "@/lib/noms";
import { useTelephone } from "@/hooks/use-telephone";
import { useTravauxModeles } from "@/hooks/use-travaux-modeles";
import { composerConstat, contredites, dureeCourte, enAttente, passageEnCours } from "./foyer-logique";
import { ageMesure, libelleFraicheur, lireDisque, nomDisque } from "./pouls";

interface Lien { libelle: string; vue: string; param?: string | null }

/** Une ligne d'état : ce que c'est, où ça en est, où aller. Seul ce qui demande quelque chose prend de la couleur. */
function Ligne({ cle, ton, valeur, detail, liens }: { cle: string; ton?: "vif" | "mal"; valeur: ReactNode; detail?: ReactNode; liens: Lien[] }) {
  const setActiveView = useCockpitStore((x) => x.setActiveView);
  return (
    <div className={s.li} data-ligne={cle} data-ton={ton} style={{ gridTemplateColumns: "minmax(0, 1fr)" }}>
      <div className="min-w-0"><p>{valeur}</p><small>{[cle, detail].filter(Boolean).join(" · ")}</small></div>
      <div className={s.rang}>
        {liens.map((l) => <button key={l.libelle} className={s.lien} onClick={() => setActiveView(l.vue, l.param ?? null)}>{l.libelle}</button>)}
      </div>
    </div>
  );
}

function useMaintenant(pasMs = 30_000) {
  const [t, setT] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setT(new Date()), pasMs);
    return () => clearInterval(id);
  }, [pasMs]);
  return t;
}

/** Sa propre horloge à la seconde : le reste du Foyer n'a pas à se redessiner
 *  chaque seconde pour qu'un âge de mesure reste juste. */
function Fraicheur({ recuLe }: { recuLe: string | undefined }) {
  const t = useMaintenant(1000);
  const { texte, figee } = libelleFraicheur(ageMesure(recuLe, t.getTime()));
  return <p className={`${s.note} ${figee ? s.mal : ""} mt-2`} data-fraicheur={figee ? "figee" : "vive"}>{MAJ(texte)}</p>;
}

/** Une demande écrite ici ouvre une conversation, texte déjà posé : rien ne part sans Entrée dans le Dialogue. */
function Demander() {
  const [texte, setTexte] = useState("");
  const ouvrir = useMutation({ mutationFn: (t: string) => ouvrirNouvelle({ texte: t }) });
  const envoyer = (e: FormEvent) => { e.preventDefault(); if (texte.trim()) ouvrir.mutate(texte.trim()); };
  return (
    <div className="min-w-0">
      <form className={s.dire} onSubmit={envoyer}>
        <input aria-label="Demander à Hermes" placeholder="Demande quelque chose à Hermes" value={texte} onChange={(e) => setTexte(e.target.value)} />
        <button type="submit" disabled={!texte.trim() || ouvrir.isPending}>Continuer</button>
      </form>
      {ouvrir.isError ? <p role="alert" className={`${s.note} ${s.mal} mt-1`}>La conversation ne s&apos;est pas ouverte. Réessaie.</p> : null}
    </div>
  );
}

const sansPrefixe = (t: string) => t.replace(/^Interpreted goal:\s*/i, "");
const MAJ = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

export function FoyerView() {
  const maintenant = useMaintenant();
  const situation = useCockpitOverview();
  const approbations = useApprovals();
  const liste = useAttente();
  const sante = useSystemHealth();
  const ressources = useResourcePouls();
  const flotte = useSystemModelRoles();
  const agents = useAgents();
  const routines = useRoutines();
  const briefing = useBriefing();
  const disques = useDisques();
  const banc = useBanc();
  // Même clé que l'écran Quotidien : une seule lecture pour les deux.
  const semaine = useQuery({ queryKey: ["quotidien", ""], queryFn: () => quotidienClient.lire(""), staleTime: 60_000, refetchInterval: 300_000, retry: false });
  const evenements = useCockpitStore((x) => x.liveEvents);
  const mesure = useCockpitStore((x) => x.mesureSysteme);
  const telephone = useTelephone();
  const [vue, setVue] = useState<"jour" | "semaine">("jour");
  const [choisi, setChoisi] = useState<string | null>(null);
  const [ouvert, setOuvert] = useState(false);
  const bilan = useBilan(vue === "semaine");
  const choisir = useCallback((cle: string | null) => { setChoisi(cle); setOuvert(true); }, []);
  const fermer = useCallback(() => setOuvert(false), []);

  const d = situation.data;
  const nowMs = maintenant.getTime();
  const pression = useMemo(() => lirePression(ressources.data, mesure, d?.seuils, flotte.data?.models), [ressources.data, mesure, d?.seuils, flotte.data]);
  const recensement = useMemo(() => recenserSante(sante.data?.subsystems), [sante.data]);
  const repartition = useMemo(() => (agents.data ? repartirAgents(agents.data.map((a) => a.status)) : null), [agents.data]);
  const attente = enAttente(approbations.data);
  const mal = contredites(d, nowMs);
  const passage = passageEnCours(routines.data, nowMs);
  const resident = pression.resident?.tag ?? null;
  const actives = d?.travail.actives ?? [];
  const interrompues = d?.travail.interrompues ?? [];
  const preparation = d?.travail.preparation ?? [];

  const occupe = useTravauxModeles().find((t) => t.etat === "calcule" || t.etat === "attend");
  const travail = occupe ? {
    nom: occupe.nom, modele: nomModele(occupe.modele), attend: occupe.etat === "attend", depuis_s: occupe.depuis ? nowMs / 1000 - occupe.depuis : null,
  } : null;
  const incidents = useMemo(
    () => activiteSignificative(evenements, 30).filter((l) => l.tonalite === "probleme").map((l) => ({ quand: l.quand, texte: l.texte || l.sujet })),
    [evenements],
  );
  const b = briefing.data?.briefing ?? null;
  const [bailNom, bailModele, bailDepuis, bailVue] = [occupe?.nom, occupe?.modele, occupe?.etat === "calcule" ? occupe.depuis : null, occupe?.vue];
  const moments = useMemo(() => composerJournee({
    maintenant, routines: routines.data, briefing: b, approbations: approbations.data, situation: d, incidents, jours: semaine.data?.jours, rappels: semaine.data?.rappels, bancs: banc.data?.passes,
    travail: bailNom ? { nom: bailNom, modele: bailModele ?? "", depuis: bailDepuis ?? null, vue: bailVue ?? "models" } : null,
  }), [maintenant, routines.data, b, approbations.data, d, incidents, semaine.data, banc.data?.passes, bailNom, bailModele, bailDepuis, bailVue]);
  const h = maintenant.getHours() + maintenant.getMinutes() / 60;
  const suite = moments.filter((m) => m.a > h);
  const rdv = suite.find((m) => m.cle.startsWith("rdv:") && m.a < 24);
  const nbPanne = recensement?.enPanne ?? 0;
  const presse = liste.data?.lignes.find((l) => l.urgence === "maintenant");

  const fragments = composerConstat({
    travail, actives, passage, modele: resident ? nomModele(resident) : null, nbContredites: mal.length, nbAttente: liste.data?.compte ?? attente?.length ?? null,
    nbPanne, nbInterrompues: interrompues.length, rendezVous: rdv ? { nom: rdv.nom, heure: rdv.heure } : null,
  });
  const forme: Forme = nbPanne ? "defaut" : presse ? "question" : actives.length || passage || travail ? "travail" : "pense";
  const valeurEnCours = passage ? `${passage.nom}${passage.depuis_s !== null ? `, depuis ${dureeCourte(passage.depuis_s)}` : ""}`
    : actives.length ? `${pluriel(actives.length, "travail en cours", "travaux en cours")} · ${sansPrefixe(actives[0].titre).slice(0, 70)}`
    : travail ? `${travail.nom} : ${travail.modele}${travail.attend ? " attend la carte" : travail.depuis_s !== null ? `, depuis ${dureeCourte(travail.depuis_s)}` : ""}`
    : d ? "Aucun travail actif" : "Non mesuré";
  const etat: EnCeMoment = nbPanne ? {
    quand: "En ce moment", ton: "mal", titre: nbPanne > 1 ? `${nbPanne} services ne répondent plus` : `${nomSousSysteme(recensement!.problemes[0].nom)} ne répond plus`,
    detail: recensement!.problemes.filter((p) => p.statut === "UNHEALTHY").slice(0, 3).map((p) => p.message || nomSousSysteme(p.nom)).join(" ; "), lien: { libelle: "Ouvrir la Garde", vue: "system" },
  } : actives.length || passage || travail ? {
    quand: "En ce moment", titre: passage?.nom ?? (actives.length ? sansPrefixe(actives[0].titre) : travail!.nom),
    detail: [actives[0]?.tache ? `Tâche « ${actives[0].tache.titre.slice(0, 60)} »` : "", travail ? `${travail.modele}${travail.attend ? " attend la carte" : travail.depuis_s !== null ? `, depuis ${dureeCourte(travail.depuis_s)}` : ""}` : "",
      actives[0]?.progression?.pct != null ? `${actives[0].progression.pct} % des tâches terminées` : ""].filter(Boolean).join(". "),
    lien: { libelle: "Suivre", vue: actives.length || !occupe ? "factory" : occupe.vue === "models" ? "bancs" : occupe.vue },
  } : { quand: "En ce moment", titre: d ? "Aucun travail en cours" : "Situation non mesurée", lien: { libelle: "Nouveau travail", vue: "commande" } };

  const erreurLecture = situation.error ? (situation.error as Error).message : null;
  const charges = mesure?.loaded_models ?? null;
  const lectures = useMemo(() => disques.data?.map((x) => lireDisque(x)) ?? null, [disques.data]);
  const vu = choisi ? moments.find((m) => m.cle === choisi) : undefined;
  const fiche = vue === "semaine" ? <BilanSemaine b={bilan.data} erreur={bilan.isError} />
    : vu ? <FicheMoment m={vu} briefing={b} />
    : <FicheMaintenant etat={etat} attente={liste.data} suite={suite} journee={touteLaJournee(semaine.data?.jours, maintenant)} onChoisir={choisir} />;
  const date = MAJ(maintenant.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }));

  return (
    <div className={s.page}>
      <header className={s.tete}>
        <div className="min-w-0">
          <p className={s.date}>{date}</p>
          <h1 data-constat>
            {situation.isLoading ? "Lecture de la situation…" : fragments.map((f, i) => <span key={i} className={f.ton === "vif" ? s.vif : f.ton === "mal" ? s.mal : undefined}>{f.t}</span>)}
          </h1>
          {erreurLecture && <p className={`${s.mal} mt-2 text-corps`}>Situation illisible : {erreurLecture}. Aucun travail n&apos;est supposé au repos.</p>}
        </div>
        <Demander />
      </header>
      <div className={s.avis}><AccueilInstallation /><AvisMisesAJour /></div>

      <section className={s.scene} data-presse={vue === "jour" && (nbPanne > 0 || !!presse)} aria-label={vue === "jour" ? "Ta journée" : "Ta semaine"}>
        <div className={s.gauche}>
          <div className={s.vues}>
            <h2>{vue === "jour" ? "Ta journée" : "Ta semaine"}</h2>
            <Segment label="Période" valeur={vue} onChange={setVue} options={[{ id: "jour", label: "Aujourd'hui" }, { id: "semaine", label: "Semaine" }]} />
          </div>
          {vue === "jour" ? <NueeJournee moments={moments} maintenant={maintenant} forme={forme} choisi={vu ? choisi : null} onChoisir={choisir} />
            : <NueeSemaine jours={bilan.data?.jours ?? []} />}
          {vue === "semaine" && telephone ? <div className={`${s.vues} justify-start`}><button className={s.lien} onClick={() => setOuvert(true)}>Lire le bilan</button></div> : null}
        </div>
        <aside className={s.detail} aria-live="polite">{telephone && vu ? <FicheMaintenant etat={etat} attente={liste.data} suite={[]} journee={[]} onChoisir={choisir} /> : fiche}</aside>
      </section>
      {telephone && ouvert ? <Fenetre titre={vue === "semaine" ? "Ta semaine" : vu ? vu.nom : "Maintenant"} onFermer={fermer}><div className="flex flex-col gap-3 text-corps">{fiche}</div></Fenetre> : null}

      <div className={s.colonnes}>
        <AToi liste={liste.data} erreur={liste.isError}><Activites /></AToi>
        <section aria-label="Reprendre">
          <h2>Reprendre</h2>
          <FilmEnCours />
          <Reprendre interrompues={interrompues} />
        </section>
        <section aria-label="La maison">
          <h2>La maison</h2>
          <Ligne cle="Machine" ton={nbPanne || pression.vram.niveau === "critique" ? "mal" : undefined}
            valeur={!recensement ? "Non mesuré" : nbPanne ? pluriel(nbPanne, "service en panne", "services en panne")
              : recensement.degrades ? pluriel(recensement.degrades, "service ralenti", "services ralentis") : "Tous les services répondent"}
            detail={[
              recensement ? libelleCouverture(recensement) : null,
              pression.vram.niveau === "critique" ? `mémoire de la carte ${LIBELLE_NIVEAU.critique}` : null,
              sante.data ? `en marche depuis ${dureeCourte(sante.data.uptime_seconds)}` : null,
            ].filter(Boolean).join(" · ")}
            liens={[{ libelle: "Garde", vue: "system" }, { libelle: "Workspace", vue: "workspace" }, { libelle: "Flux complet", vue: "system", param: "evenements" }]} />
          <div data-ligne="Stockage" className="py-2">
            {!lectures ? <p className={s.note}>{disques.isLoading ? "Lecture des disques…" : "Disques non lus"}</p> : lectures.map((x) => (
              <div key={x.nom} data-disque={x.nom} title={[x.type, x.modele, x.montages || "aucun point de montage"].join(" · ")} className="py-1.5">
                <div className="flex justify-between gap-3 text-corps"><span className="min-w-0 truncate">{nomDisque(x)}</span><span className={`whitespace-nowrap ${x.plein ? s.mal : ""}`}>{x.pct === null ? "non mesuré" : `${Math.round(x.pct)} %`}</span></div>
                {x.pct === null ? null : <GrainsPart part={x.pct / 100} nom={`Occupation de ${nomDisque(x)}`} texte={x.texte} plein={x.plein} />}
                <p className={s.note}>{x.texte}</p>
              </div>
            ))}
          </div>
          <details className={s.plus} open={mal.length > 0 || undefined}>
            <summary>État détaillé</summary>
            <Ligne cle="En cours" ton={actives.length || passage || travail ? "vif" : undefined} valeur={valeurEnCours}
              detail={d ? [
                interrompues.length ? `${pluriel(interrompues.length, "travail interrompu", "travaux interrompus")} à reprendre` : null,
                preparation.length ? `${preparation.length} en préparation — non lancées` : null,
                !actives.length && !passage && !interrompues.length && !preparation.length ? `${pluriel(d.compte.executions, "exécution")} depuis le début` : null,
              ].filter(Boolean).join(" · ") : undefined}
              liens={[{ libelle: "Suivre", vue: "factory" }, { libelle: "Nouveau travail", vue: "commande" }]} />
            <Ligne cle="À relire" ton={mal.length ? "mal" : undefined}
              valeur={!d ? "Non mesuré" : mal.length ? `${pluriel(mal.length, "travail annoncé terminé", "travaux annoncés terminés")}, contredit${mal.length > 1 ? "s" : ""} par le disque` : "Aucun résultat contredit"}
              detail={mal.length ? `${mal[0].projet?.nom ?? "sans projet"} · ${sansPrefixe(mal[0].titre).slice(0, 60)}` : undefined}
              liens={[{ libelle: mal.length ? "Relire" : "Registre", vue: "execution" }]} />
            <Ligne cle="Cerveau"
              valeur={flotte.isLoading ? "Non mesuré" : charges?.length ? charges.map((m) => nomModele(m.name)).join(", ") : resident ? nomModele(resident) : "Aucun modèle chargé"}
              detail={[
                flotte.data ? `${pluriel(flotte.data.models.length, "modèle installé", "modèles installés")}` : null,
                repartition ? `${repartition.disponibles}/${repartition.total} agents prêts ou occupés${repartition.etats.filter((e) => ["FAILED", "PAUSED", "RECOVERING"].includes(e.cle)).map((e) => ` · ${e.libelle} ${e.n}`).join("")}` : null,
              ].filter(Boolean).join(" · ") || undefined}
              liens={[{ libelle: "Arsenal", vue: "models" }, { libelle: "Agents", vue: "agents" }, { libelle: "Sécurité", vue: "security" }, { libelle: "Validation", vue: "validation" }]} />
            <Fraicheur recuLe={mesure?.recu_le} />
          </details>
        </section>
      </div>
      <Decouverte />
    </div>
  );
}
