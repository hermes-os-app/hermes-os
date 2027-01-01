"use client";

/** Garde › Services et machine : les services d'abord, puis les modèles, les pièces internes, le moteur de l'agent,
 *  l'installation et les diagnostics. Au téléphone, seuls les services arrivent dépliés. Le param de navigation « routes »
 *  (raccourci de la palette) et « maj » (avis de mise à jour) ouvrent directement le bon diagnostic. */
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { pluriel } from "@/lib/noms";
import { useCockpitStore } from "@/hooks/use-store";
import { useHarnais, useSystemStatistics } from "@/hooks/use-api";
import { operationsClient } from "@/services/client";
import { EtatInstallation } from "@/features/installation/etat-installation";
import { Bornier } from "./services-bornier";
import { MisesAJour, aMettreAJour, useMaj } from "@/features/system/mises-a-jour";
import { Diagnostics, VUES_DIAGNOSTIC, type VueDiagnostic } from "./services-diagnostics";
import { Disjoncteurs } from "./services-disjoncteurs";
import { RuntimeModele } from "./services-runtime-modele";
import { Chargement, Erreur, KV, Replie } from "./garde-ui";
import { DePartout } from "./de-partout";
import { EssaiDeNuit } from "./essai-de-nuit";
import { EssaisLents } from "./essais-lents";
import { Sauvegardes } from "./sauvegardes";

export function ServicesView() {
  const param = useCockpitStore((s) => s.activeViewParam);
  const diagnosticDemande = VUES_DIAGNOSTIC.includes(param as VueDiagnostic) ? (param as VueDiagnostic) : null;
  const majDemandee = param === "maj";
  const installationDemandee = param === "installation";
  const prets = aMettreAJour(useMaj().data).length;
  const [vue, setVue] = useState<VueDiagnostic>(diagnosticDemande ?? "flux");

  // Un raccourci vers un diagnostic précis : on le choisit, puis on y fait
  // défiler la page une fois les panneaux remplis.
  useEffect(() => {
    if (!diagnosticDemande && !majDemandee && !installationDemandee) return;
    if (diagnosticDemande) setVue(diagnosticDemande);
    const aller = () => document.getElementById(majDemandee ? "garde-maj" : installationDemandee ? "garde-installation" : "garde-diagnostics")?.scrollIntoView({ block: "start" });
    aller();
    const t = window.setTimeout(aller, 1200);
    return () => window.clearTimeout(t);
  }, [diagnosticDemande, majDemandee, installationDemandee]);

  return (
    <div className="min-w-0 pb-10">
      <Disjoncteurs />
      <div className="mt-8">
        <Replie titre="Mises à jour" id="garde-maj" ouvertParDefaut={majDemandee || prets > 0} resume={prets ? pluriel(prets, "prête") : "rien à installer"}><MisesAJour /></Replie>
        <Sauvegardes />
        <DePartout />
        <EssaiDeNuit />
        <EssaisLents />
        <Replie titre="Modèles" auTelephone><RuntimeModele /></Replie>
        <Replie titre="Pièces internes" auTelephone><Bornier /></Replie>
        <Replie titre="Moteur de l'agent" auTelephone><Compteurs /></Replie>
        <Replie titre="État de l'installation" id="garde-installation" auTelephone ouvertParDefaut={installationDemandee}><EtatInstallation /><Installation /></Replie>
        <Diagnostics vue={vue} onVue={setVue} ouvert={diagnosticDemande !== null} />
      </div>
    </div>
  );
}

/** Les compteurs internes que le pied de page affichait en permanence (« Harnais jetable », « Runtimes 1/9 »),
 *  avec ce qu'ils veulent dire (2026-12-23). */
function Compteurs() {
  const { data: harnais } = useHarnais();
  const { data: stats } = useSystemStatistics();
  return (
    <div data-testid="compteurs">
      <KV k="Sessions de l'agent" v={harnais === undefined ? "non lu" : harnais.pret ? `prêtes, ${harnais.sessions_ouvertes} en cours` : "un agent neuf à chaque tâche"} />
      <KV k="Agents en activité" v={stats ? `${stats.agents_active} sur ${stats.agents_total}` : "non lu"} />
      <KV k="Moteurs disponibles" v={stats ? `${stats.runtimes_healthy} sur ${stats.runtimes_total}` : "non lu"} />
      {harnais && !harnais.pret ? <p className="mt-2 text-corps text-hermes-muted">{harnais.explication}</p> : null}
    </div>
  );
}

/** L'installation : version du code, racine d'état, contrôles du self-check
 *  (`/operations/installation`). Les versions de l'agent et de llama.cpp sont
 *  dans Mises à jour (diagnostics) et Hermes Agent. */
function Installation() {
  const q = useQuery({ queryKey: ["operations", "installation"], queryFn: operationsClient.installation, refetchInterval: 30_000 });
  const bloc = q.data;
  const d = bloc?.donnees;
  const controles = d?.sante.controles ?? [];
  const ok = controles.filter((c) => c.etat === "ok").length;
  return (
    <div data-testid="installation">
      {d ? <p className="text-corps text-hermes-text">{ok === controles.length ? "Tout est en place." : `${pluriel(controles.length - ok, "contrôle")} à regarder sur ${controles.length}.`}</p> : null}
      {q.isPending ? <Chargement quoi="Lecture de l'installation" /> : q.isError ? <Erreur quoi="Installation illisible" erreur={q.error} />
        : !bloc?.disponible || !d ? <p className="py-2 text-corps text-hermes-muted">Non mesurable : {bloc?.raison ?? "la source n'a pas répondu"} ({bloc?.source ?? "source inconnue"}).</p>
        : (
          <div className="mt-2 border-t border-[var(--line)]">
            <KV k="Version du code" v={d.version_du_code} />
            <KV k="Version installée" v={d.version_installee ?? "installation antérieure au versionnement"} terne={d.version_installee === null} />
            <KV k="Dossier des données" v={d.racine_d_etat} titre={d.racine_d_etat} />
            {controles.map((c) => (
              <KV key={c.nom} k={c.nom} v={c.detail || c.etat} terne={c.etat === "indisponible"} titre={`${c.etat}${c.critique ? ", indispensable" : ""}`} />
            ))}
          </div>
        )}
    </div>
  );
}
