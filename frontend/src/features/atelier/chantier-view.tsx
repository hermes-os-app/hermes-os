"use client";

import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { Bouton, Etiquette, Fissure, Pt, Segment } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { useLoadedModels } from "@/hooks/use-api";
import { useListeExecutions } from "@/hooks/use-executions";
import { useModelesRolesFactory } from "@/hooks/use-model-overrides";
import { EnCeMoment } from "@/components/en-ce-moment";
import { useCockpitStore } from "@/hooks/use-store";
import {
  useEtatFactory, useFluxFactory, useRolesFactory, useTravailFactory, useTravauxFactory,
} from "@/hooks/use-factory";
import { LIBELLES_PHASE } from "@/lib/flux-execution";
import { ExecutionViewer } from "@/features/execution-viewer/execution-viewer";
import { StationsPlan } from "@/features/factory/stations-plan";
import { duree, LIBELLE_ETAT, modelesParEtape, occupation } from "@/features/factory/modele";
import type { TravailFactory } from "@/services/client";
import { estArchive, estTravailEssai } from "./blocage";
import { useAllerAuTableau } from "./canevas";
import { ChaineStations, Compteur } from "./chaine";
import { usePrefsScene } from "./prefs-scene";
import { ActionsTravail, causeDe, DetailTravail, erreurTexte, PreuveDisque } from "./travail";
import { estEtatActif } from "./verdict";

// Chargée à la demande seulement : three.js n'entre pas dans le paquet principal, et rien ne tourne tant que
// l'opérateur n'a pas ouvert l'écran.
const Scene3D = dynamic(() => import("@/features/factory/scene-3d"), {
  ssr: false,
  loading: () => <p className="p-4 text-corps text-hermes-muted">Chargement de la scène…</p>,
});

/** Atelier › En cours : ce qui tourne dans la Factory maintenant. La ville 3D est la pièce centrale ; à droite, les
 *  bons de travail en cours (travaux longs de la Factory et petites missions vivantes), les bloqués marqués d'une
 *  fissure avec leur raison. Un travail terminé passe dans l'Historique ; un essai de banc bloqué reste dans « T'attend »,
 *  où il se range (2026-12-23 : dix-huit d'entre eux noyaient le travail réel). */
export function ChantierView({ ouvrir }: { ouvrir?: { id: string; n: number } | null } = {}) {
  const flux = useFluxFactory();
  const direct = flux === "open";
  const travaux = useTravauxFactory(direct);
  const etat = useEtatFactory(direct);
  const executions = useListeExecutions();
  const [choisi, setChoisi] = useState<string | null>(ouvrir?.id ?? null);
  const [execChoisie, setExecChoisie] = useState<string | null>(null);
  const [suivi, setSuivi] = useState(false);
  const [jetonVue, setJetonVue] = useState(0);
  const [reglages, setReglages] = useState(false);
  const [prefs, majPrefs] = usePrefsScene();
  const detail = useTravailFactory(choisi, direct).data;
  const roles = useRolesFactory();
  const modelesRoles = useModelesRolesFactory();
  const residents = useLoadedModels();
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const aller = useAllerAuTableau();
  const nouveau = () => (aller ? aller("entree") : setActiveView("commande"));
  useEffect(() => { if (ouvrir) { setExecChoisie(null); setChoisi(ouvrir.id); } }, [ouvrir]);

  const tous = useMemo(() => travaux.data ?? [], [travaux.data]);
  const liste = useMemo(() => tous.filter((t) => !estArchive(t) && !(t.statut === "BLOCKED" && estTravailEssai(t))), [tous]);
  const stations = useMemo(() => occupation(liste), [liste]);
  const modeles = useMemo(
    () => modelesParEtape(roles.data?.roles ?? [], modelesRoles.data?.roles ?? [], (residents.data?.models ?? []).map((m) => m.name)),
    [roles.data, modelesRoles.data, residents.data],
  );
  const actifs = useMemo(
    () => liste.filter((t) => estEtatActif(t.statut)).sort((a, b) => Number(b.statut === "BLOCKED") - Number(a.statut === "BLOCKED")),
    [liste],
  );
  const finis = useMemo(
    () => tous.filter((t) => !estEtatActif(t.statut) && !estTravailEssai(t)).sort((a, b) => b.modifie_le - a.modifie_le).slice(0, 3), [tous]);
  const missionsVives = (executions.data ?? []).filter((e) => e.vivant);
  const bloques = liste.filter((t) => t.statut === "BLOCKED").length;
  const attente = liste.filter((t) => t.statut === "WAITING_APPROVAL").length;
  const enCours = etat.data?.en_cours.length ?? null;
  const plan = <StationsPlan stations={stations} onChoisir={setChoisi} />;
  const ouvert = choisi !== null || execChoisie !== null;

  return (
    <div className="chantier-racine flex flex-col gap-3" style={{ height: "calc(100vh - var(--bar-h) - var(--foot-h) - 40px)", minHeight: 560 }}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <Compteur n={enCours} label="en cours" etat="v" />
        <Compteur n={etat.data ? attente : null} label="à approuver" etat="v" />
        <Compteur n={etat.data ? bloques : null} label="bloqués" etat="a" />
        <Bouton variante="p" petit className="ml-auto" onClick={nouveau}>Nouveau travail</Bouton>
        {!direct && (
          <span role="status" className="b-mono text-petit text-hermes-gold">
            Temps réel déconnecté : cette page se relit toutes les 5 secondes.
          </span>
        )}
      </div>
      {travaux.isError && (
        <p role="alert" className="text-petit text-hermes-alarm">Lecture des travaux impossible : {erreurTexte(travaux.error)}</p>
      )}

      <div className="chantier-grille grid min-h-0 flex-1 gap-5" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(320px, 36%)" }}>
        <section className="flex min-h-0 min-w-0 flex-col gap-2" aria-label="La Factory">
          <div className="flex flex-wrap items-center gap-2">
            <Segment label="Vue de la Factory" valeur={prefs.vue} onChange={(v) => majPrefs({ vue: v })}
              options={[{ id: "scene", label: "En 3D" }, { id: "plan", label: "En liste" }]} />
            {prefs.vue === "scene" && (
              <button type="button" className="min-h-8 px-2 text-corps text-hermes-muted hover:text-hermes-text-bright" aria-expanded={reglages}
                onClick={() => setReglages((v) => !v)}>Réglages de la vue 3D</button>
            )}
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Commandes de la scène">
              {prefs.vue === "scene" && reglages && (
                <>
                  <div className="b-seg">
                    <button type="button" className={suivi ? "on" : ""} aria-pressed={suivi} disabled={!choisi}
                      title="La caméra suit le travail choisi" onClick={() => setSuivi((v) => !v)}>Suivre</button>
                    <button type="button" onClick={() => { setSuivi(false); setJetonVue((n) => n + 1); }}>Vue d&apos;ensemble</button>
                  </div>
                  <Segment label="Qualité de rendu" valeur={prefs.qualite} onChange={(q) => majPrefs({ qualite: q })}
                    options={[{ id: "standard", label: "Standard" }, { id: "frugal", label: "Frugal" }]} />
                  <Segment label="Cadence" valeur={String(prefs.fps) as "30" | "60"} onChange={(f) => majPrefs({ fps: Number(f) as 30 | 60 })}
                    options={[{ id: "30", label: "30 images/s" }, { id: "60", label: "60 images/s" }]} />
                  <span className="text-petit text-hermes-muted">Occupe environ 180 Mio de la carte graphique tant qu&apos;elle est ouverte.</span>
                </>
              )}
            </div>
          </div>
          <div className="chantier-scene relative min-h-[300px] flex-1 overflow-hidden border border-hermes-border">
            {prefs.vue === "scene" ? (
              <Scene3D stations={stations} onChoisir={setChoisi} repli={plan} qualite={prefs.qualite} fps={prefs.fps}
                suivi={suivi && choisi ? choisi : null} jetonVue={jetonVue} />
            ) : (
              <div className="h-full overflow-y-auto p-3">{plan}</div>
            )}
          </div>
          {/* La vue en liste montre déjà les six étapes : la chaîne n'accompagne que la 3D. */}
          {prefs.vue === "scene" && <ChaineStations stations={stations} modeles={modeles} detail={detail} onChoisir={(id) => { setExecChoisie(null); setChoisi(id); }} />}
        </section>

        <aside className="flex min-h-0 min-w-0 flex-col border border-hermes-border bg-hermes-surface/60" aria-label="Bons de travail en cours">
          {ouvert ? (
            <div className="flex min-h-0 flex-1 flex-col">
              <div className="flex items-center justify-between gap-3 border-b border-hermes-border px-5 py-3">
                <Etiquette><span title={execChoisie ?? choisi ?? undefined}>{execChoisie ? "Détail de la mission" : detail?.titre ?? "Détail du travail"}</span></Etiquette>
                <Bouton petit variante="f" onClick={() => { setChoisi(null); setExecChoisie(null); }}>Fermer</Bouton>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
                {execChoisie ? <ExecutionViewer key={execChoisie} id={execChoisie} /> : choisi && <DetailTravail id={choisi} direct={direct} />}
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-baseline justify-between border-b border-hermes-border px-5 py-3">
                <Etiquette>Travaux ouverts</Etiquette>
                <span className="text-petit text-hermes-muted">{actifs.length + missionsVives.length || "aucun"}</span>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                {travaux.isLoading && <p className="p-5 text-corps text-hermes-muted">Chargement des travaux…</p>}
                {!travaux.isLoading && !actifs.length && !missionsVives.length && (
                  <div className="space-y-5 p-5">
                    <div className="space-y-2">
                      <p className="text-lu text-hermes-text">Aucun travail dans l&apos;Atelier.</p>
                      <p className="text-corps text-hermes-muted">Décris ce que tu veux construire : son avancement s&apos;affichera ici.</p>
                    </div>
                    <EnCeMoment sauf="atelier" note="Un travail lancé maintenant attendra que la carte se libère." />
                    {finis.length > 0 && (
                      <section aria-label="Derniers travaux" className="space-y-1">
                        <Etiquette>Derniers travaux</Etiquette>
                        <ul>
                          {finis.map((t) => (
                            <li key={t.id}>
                              <button type="button" onClick={() => setChoisi(t.id)} className="flex min-h-10 w-full items-center gap-2 text-left text-corps text-hermes-text hover:text-hermes-text-bright">
                                <Pt etat={t.statut === "FAILED" ? "a" : undefined} /><span className="min-w-0 flex-1 truncate" title={t.titre}>{t.titre}</span>
                                <small className="text-petit text-hermes-muted">{LIBELLE_ETAT[t.statut as keyof typeof LIBELLE_ETAT] ?? t.statut}</small>
                              </button>
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}
                  </div>
                )}
                {actifs.map((t) => <BonDeTravail key={t.id} t={t} onDetail={() => setChoisi(t.id)} />)}
                {missionsVives.map((e) => (
                  <div key={e.id} className="relative border-b border-hermes-border px-5 py-4">
                    <button type="button" className="w-full text-left" onClick={() => setExecChoisie(e.id)}>
                      <div className="flex items-center gap-2">
                        <Pt etat="v" />
                        <span className="min-w-0 flex-1 truncate text-lu text-hermes-text-bright">{e.titre || e.id}</span>
                        <span className="b-mono text-petit text-hermes-muted">{e.mode === "objectif" ? "objectif" : "petit travail"}</span>
                      </div>
                      <p className="mt-1 text-corps text-hermes-muted">
                        {LIBELLES_PHASE[e.phase] ?? e.phase}{e.projet ? ` · ${e.projet}` : ""}{e.taches > 0 ? ` · ${Math.round(e.progression)} % de ${pluriel(e.taches, "tâche")}` : ""}
                      </p>
                    </button>
                  </div>
                ))}
              </div>
              <p className="border-t border-hermes-border px-5 py-3 text-corps leading-relaxed text-hermes-muted">
                Un travail terminé passe dans l&apos;Historique, avec ses preuves.
              </p>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

/** Un bon de travail : l'objet du travail, son étape, la preuve disque, les gestes que son état permet. Un travail
 *  bloqué porte la fissure et sa raison en une phrase — une attente de ressource n'est pas un échec du modèle. */
function BonDeTravail({ t, onDetail }: { t: TravailFactory; onDetail: () => void }) {
  const bloque = t.statut === "BLOCKED";
  const cause = causeDe(t);
  const etape = LIBELLE_ETAT[(bloque || t.statut === "PAUSED" ? t.etat_avant_blocage || t.statut : t.statut) as keyof typeof LIBELLE_ETAT] ?? t.statut;
  return (
    <article className="relative space-y-3 border-b border-hermes-border px-5 py-4">
      {bloque && <Fissure />}
      <div>
        <div className="flex items-center gap-2">
          <Pt etat={t.en_cours ? "v" : bloque ? "a" : undefined} />
          <h3 className="min-w-0 flex-1 truncate text-[15px] text-hermes-text-bright" title={t.titre}>{t.titre}</h3>
        </div>
        <p className="mt-1 text-corps text-hermes-muted">
          {bloque ? "Bloqué à l'étape « " : t.statut === "PAUSED" ? "Suspendu à l'étape « " : "Étape « "}{etape.toLowerCase()} »
          {t.reprises ? ` · ${pluriel(t.reprises, "réparation")} sur ${t.max_reprises}` : ""}
          {t.en_cours ? ` · ${duree(t.modifie_le, null)}` : ""}
        </p>
      </div>
      {cause && <p className={`text-corps ${bloque ? "text-hermes-alarm" : "text-hermes-gold"}`}>{cause}</p>}
      {t.changements && <PreuveDisque t={t} />}
      <ActionsTravail t={t} onDetail={onDetail} />
    </article>
  );
}
