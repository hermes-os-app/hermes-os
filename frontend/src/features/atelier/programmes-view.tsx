"use client";

import { useState } from "react";
import { Bouton, Etiquette, Pt } from "@/components/braise";
import { useProjects } from "@/hooks/use-api";
import {
  useAnnulerProgramme, useCreerProgramme, useFluxFactory, useProgrammesFactory, useProposerJalons,
  useReprendreProgramme, useValiderProgramme,
} from "@/hooks/use-factory";
import { useCockpitStore } from "@/hooks/use-store";
import type { JalonFactory, ProgrammeFactory } from "@/services/client";
import { useAllerAuTableau } from "./canevas";
import { Deux } from "./pieces";
import { erreurTexte } from "./travail";

const STATUT_PROGRAMME: Record<ProgrammeFactory["statut"], string> = {
  propose: "Proposé", en_cours: "En cours", bloque: "Bloqué", termine: "Terminé", annule: "Annulé",
};
const STATUT_JALON: Record<JalonFactory["statut"], string> = {
  a_faire: "À faire", en_cours: "En cours", termine: "Terminé", echoue: "Échoué",
};

/** Combien de jalons sont terminés : un compte lu dans le programme, jamais estimé. */
export function avancement(p: Pick<ProgrammeFactory, "jalons">): string {
  const faits = p.jalons.filter((j) => j.statut === "termine").length;
  return `${faits}/${p.jalons.length}`;
}

/** Atelier › Programmes : un gros projet découpé en jalons, chacun un travail complet de la Factory. Rien ne tourne
 *  avant « Valider » ; sans jalons saisis, le rôle de planification les propose. Les routes existaient depuis le
 *  chantier Programmes, sans écran. */
export function ProgrammesView() {
  const direct = useFluxFactory() === "open";
  const programmes = useProgrammesFactory(direct);
  const [choisi, setChoisi] = useState<string | null>(null);
  const liste = programmes.data ?? [];
  const programme = liste.find((p) => p.id === choisi) ?? null;

  return (
    <Deux>
      <section className="space-y-5" aria-label="Gros projets">
        <p className="text-corps text-hermes-muted">Décris tout le projet : il sera découpé en étapes, que tu valides avant le départ.</p>
        <NouveauProgramme onCree={(id) => setChoisi(id)} />
        {programmes.isLoading && <p className="text-corps text-hermes-muted">Chargement des programmes…</p>}
        {programmes.isError && <p role="alert" className="text-corps text-hermes-alarm">Programmes illisibles : {erreurTexte(programmes.error)}</p>}
        {!programmes.isLoading && !programmes.isError && !liste.length && (
          <p className="text-corps text-hermes-muted">Aucun gros projet pour l&apos;instant.</p>
        )}
        <ul className="divide-y divide-hermes-border border border-hermes-border">
          {liste.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => setChoisi(p.id)} aria-pressed={choisi === p.id}
                className={`flex w-full items-center gap-3 px-3 py-2.5 text-left ${choisi === p.id ? "bg-hermes-elevated" : "hover:bg-hermes-elevated/40"}`}>
                <Pt etat={p.statut === "termine" ? "v" : p.statut === "bloque" ? "a" : undefined} />
                <span className="min-w-0 flex-1 truncate text-corps text-hermes-text-bright">{p.titre}</span>
                <span className="b-mono text-petit text-hermes-muted">{STATUT_PROGRAMME[p.statut]} · {avancement(p)}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section aria-label="Détail du projet">
        {programme ? <DetailProgramme key={programme.id} p={programme} />
          : <p className="text-corps text-hermes-muted">Choisis un projet pour voir ses étapes.</p>}
      </section>
    </Deux>
  );
}

function NouveauProgramme({ onCree }: { onCree: (id: string) => void }) {
  const projets = useProjects();
  const creer = useCreerProgramme();
  const [titre, setTitre] = useState("");
  const [demande, setDemande] = useState("");
  const [projet, setProjet] = useState("");
  const pret = titre.trim() && demande.trim() && projet;

  return (
    <form className="space-y-3 border border-hermes-border p-3" aria-label="Nouveau programme"
      onSubmit={(e) => {
        e.preventDefault();
        if (!pret) return;
        creer.mutate({ titre: titre.trim(), demande: demande.trim(), projet_id: projet, jalons: [] }, {
          onSuccess: (p) => { setTitre(""); setDemande(""); onCree((p as ProgrammeFactory).id); },
        });
      }}>
      <input aria-label="Titre du programme" value={titre} onChange={(e) => setTitre(e.target.value)} placeholder="Titre"
        className="b-champ w-full" />
      <textarea aria-label="Demande du programme" value={demande} onChange={(e) => setDemande(e.target.value)} rows={3}
        placeholder="Ce qu'il faut construire, en entier" className="b-champ w-full" />
      <select aria-label="Projet du programme" value={projet} onChange={(e) => setProjet(e.target.value)}
        className="b-champ w-full">
        <option value="">Projet…</option>
        {(projets.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <div className="flex items-center gap-3">
        <Bouton variante="p" petit type="submit" disabled={!pret || creer.isPending}>Créer</Bouton>
        <span className="text-petit text-hermes-muted">Les étapes te seront proposées ensuite.</span>
      </div>
      {creer.isError && <p role="alert" className="text-corps text-hermes-alarm">{erreurTexte(creer.error)}</p>}
    </form>
  );
}

function DetailProgramme({ p }: { p: ProgrammeFactory }) {
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const aller = useAllerAuTableau();
  const proposer = useProposerJalons();
  const valider = useValiderProgramme();
  const reprendre = useReprendreProgramme();
  const annuler = useAnnulerProgramme();
  const erreur = [proposer, valider, reprendre, annuler].find((m) => m.isError)?.error;
  const actif = p.statut === "propose" || p.statut === "en_cours" || p.statut === "bloque";

  return (
    <div className="space-y-5">
      <div>
        <Etiquette>{STATUT_PROGRAMME[p.statut]} · étapes {avancement(p)}</Etiquette>
        <h3 className="mt-2 text-titre text-hermes-text-bright">{p.titre}</h3>
        <p className="mt-2 whitespace-pre-wrap text-corps text-hermes-muted">{p.demande}</p>
        {p.raison && <p className="mt-2 text-corps text-hermes-alarm">{p.raison}</p>}
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Actions du programme">
        {p.statut === "propose" && !p.jalons.length && (
          <Bouton variante="p" petit disabled={proposer.isPending} onClick={() => proposer.mutate(p.id)}>Proposer les étapes</Bouton>
        )}
        {p.statut === "propose" && p.jalons.length > 0 && (
          <Bouton variante="p" petit disabled={valider.isPending} onClick={() => valider.mutate(p.id)}>Valider et démarrer</Bouton>
        )}
        {p.statut === "bloque" && (
          <Bouton variante="p" petit disabled={reprendre.isPending} onClick={() => reprendre.mutate(p.id)}>Reprendre</Bouton>
        )}
        {actif && (
          <Bouton variante="f" petit disabled={annuler.isPending}
            onClick={() => { if (window.confirm("Annuler ce projet et son étape en cours ?")) annuler.mutate(p.id); }}>Annuler</Bouton>
        )}
      </div>
      {erreur != null && <p role="alert" className="text-corps text-hermes-alarm">{erreurTexte(erreur)}</p>}
      {p.jalons.length === 0 ? (
        <p className="text-corps text-hermes-muted">Aucune étape pour l&apos;instant.</p>
      ) : (
        <ol className="divide-y divide-hermes-border border border-hermes-border" aria-label="Étapes">
          {p.jalons.map((j) => (
            <li key={j.n} className="space-y-1 px-3 py-2.5">
              <div className="flex items-center gap-3">
                <span className="b-mono text-petit text-hermes-muted">{j.n}</span>
                <span className="min-w-0 flex-1 truncate text-corps text-hermes-text-bright">{j.titre}</span>
                <span className="b-mono text-petit text-hermes-muted">{STATUT_JALON[j.statut]}</span>
                {j.travail_id && (
                  <Bouton variante="f" petit onClick={() => (aller ? aller("usine") : setActiveView("factory"))}>Voir l&apos;avancement</Bouton>
                )}
              </div>
              {j.criteres.length > 0 && (
                <ul className="list-disc pl-8 text-petit text-hermes-muted">{j.criteres.map((c) => <li key={c}>{c}</li>)}</ul>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
