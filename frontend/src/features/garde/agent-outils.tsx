"use client";

/** La colonne de l'agent : version et mise à jour, sauvegarde, arrêt d'urgence, puis les contrôles qui servent rarement (audit
 *  de sécurité, suggestions, recette d'un projet, ce que l'agent porte). Chacun est une commande de l'agent, par les routes
 *  `/system/agent/*` ; Hermes OS n'en tire aucune décision à sa place. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useAgentPermissions, useAgentVue, useBridgeCapabilities, useProjects } from "@/hooks/use-api";
import { majClient } from "@/services/client";
import { outilsAgentClient } from "@/services/outils-agent-client";
import { useMaj, aMettreAJour } from "@/features/system/mises-a-jour";
import { CLASSE_CHAMP, Chargement, Erreur, KV, messageErreur, quand } from "./garde-ui";

function Outil({ titre, droite, texte, children }: { titre: string; droite?: React.ReactNode; texte?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="border-t border-[var(--line)] py-4 first:border-t-0 first:pt-0">
      <h3 className="text-[17px] font-semibold text-hermes-text-bright">{titre}</h3>
      {droite ? <p className="text-corps text-hermes-text">{droite}</p> : null}
      {texte ? <p className="mt-0.5 text-corps text-hermes-muted">{texte}</p> : null}
      <div className="mt-2.5">{children}</div>
    </section>
  );
}

const Sortie = ({ s }: { s?: string }) => (s ? <pre className="b-mono mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap text-petit text-hermes-text">{s}</pre> : null);

export function Version() {
  const qc = useQueryClient();
  const bridge = useBridgeCapabilities();
  const maj = useMaj();
  const [confirme, setConfirme] = useState(false);
  const rechercher = useMutation({ mutationFn: () => majClient.verifier(), onSuccess: (d) => qc.setQueryData(["maj"], d) });
  const appliquer = useMutation({ mutationFn: () => majClient.appliquer(["hermes_agent"]), onSuccess: (d) => { setConfirme(false); qc.setQueryData(["maj"], d); } });
  const agent = maj.data?.verification.composants.hermes_agent;
  const disponible = aMettreAJour(maj.data).some((c) => c.id === "hermes_agent");
  const bloquants = maj.data?.bloquants ?? [];
  const enCours = maj.data?.operation?.statut === "en_cours";
  const installee = agent?.installee || bridge.data?.version || "version non lue";

  return (
    <section className="pb-4">
      <h3 className="text-[17px] font-semibold text-hermes-text-bright">{disponible ? "Une mise à jour est prête" : "Version"}</h3>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-lu text-hermes-text-bright" title={bridge.data?.commit ? `commit ${bridge.data.commit}` : undefined}>
        <span>{installee}</span>
        {disponible ? <><span aria-label="vers">→</span><span>{agent?.disponible}</span></> : null}
      </p>
      <p className="text-corps text-hermes-muted">{agent?.a_jour === true ? "À jour." : agent?.a_jour === null || !agent ? "Dernière vérification non lue." : "Ses réglages sont sauvegardés avant."}</p>
      {bridge.data && !bridge.data.negociee ? <p className="mt-1 text-corps text-[var(--hot)]">Le pont vers l&apos;agent ne répond pas : {bridge.data.erreur ?? "cause inconnue"}</p> : null}
      {agent?.bloque ? <p className="mt-1 text-corps text-[var(--hot)]">Bloqué : {agent.bloque}</p> : null}
      {agent?.erreur ? <p className="mt-1 text-corps text-[var(--alarm)]">{agent.erreur}</p> : null}
      {bloquants.length > 0 ? <p className="mt-1 text-corps text-[var(--hot)]">Pas maintenant : {bloquants.join(" ; ")}.</p> : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {confirme ? (
          <>
            <Bouton variante="p" disabled={appliquer.isPending} onClick={() => appliquer.mutate()}>{appliquer.isPending ? "Lancement…" : "Confirmer"}</Bouton>
            <Bouton variante="f" onClick={() => setConfirme(false)}>Annuler</Bouton>
          </>
        ) : (
          <>
            <Bouton variante={disponible ? "p" : undefined} disabled={!disponible || enCours || bloquants.length > 0} onClick={() => setConfirme(true)}>Mettre à jour</Bouton>
            <Bouton variante="f" disabled={rechercher.isPending || enCours} onClick={() => rechercher.mutate()}>{rechercher.isPending ? "Recherche…" : "Chercher maintenant"}</Bouton>
          </>
        )}
      </div>
      {rechercher.isError ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(rechercher.error)}</p> : null}
      {appliquer.isError ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(appliquer.error)}</p> : null}
    </section>
  );
}

export function Sauvegarde() {
  const qc = useQueryClient();
  const etat = useQuery({ queryKey: ["agent", "sauvegarde"], queryFn: outilsAgentClient.sauvegardeEtat });
  const lancer = useMutation({ mutationFn: outilsAgentClient.sauvegarder, onSuccess: () => void qc.invalidateQueries({ queryKey: ["agent", "sauvegarde"] }) });
  const d = etat.data?.derniere;
  const res = lancer.data;
  return (
    <Outil titre="Sauvegarde" droite={etat.isPending ? "Lecture…" : d ? `Dernière le ${quand(d.a * 1000)}, ${Math.round(d.octets / 1024 ** 2)} Mio${d.ok ? "" : ", en échec"}` : "Jamais faite"}
      texte={`Ses réglages, ses conversations et ses compétences.${etat.data?.due ? " Il est temps d'en faire une." : ""}`}>
      <div className="flex items-center gap-3">
        <Bouton disabled={lancer.isPending} onClick={() => lancer.mutate()}>{lancer.isPending ? "Sauvegarde en cours…" : "Sauvegarder maintenant"}</Bouton>
      </div>
      {etat.isError ? <Erreur quoi="État illisible" erreur={etat.error} /> : null}
      {res ? <p role="status" className={`mt-1.5 text-corps ${res.ok ? "text-[var(--ok)]" : "text-[var(--alarm)]"}`}>{res.ok ? `Archive vérifiée sur le disque : ${res.fichier}` : `Échec${res.erreurs ? ` : ${res.erreurs}` : ""}`}</p> : null}
      {lancer.isError ? <Erreur quoi="Sauvegarde" erreur={lancer.error} /> : null}
    </Outil>
  );
}

export function Audit() {
  const audit = useMutation({ mutationFn: outilsAgentClient.auditSecurite });
  const r = audit.data;
  return (
    <Outil titre="Audit de sécurité" texte="Cherche les failles connues dans ses dépendances. La liste part sur OSV.dev, seulement quand tu appuies.">
      <div className="flex items-center gap-3">
        <Bouton disabled={audit.isPending} onClick={() => audit.mutate()}>{audit.isPending ? "Audit en cours…" : "Lancer l'audit"}</Bouton>
      </div>
      {r ? <p role="status" className={`mt-1.5 text-corps ${r.ok ? "text-[var(--ok)]" : "text-[var(--alarm)]"}`}>{r.ok ? "Audit terminé." : `Audit en échec${r.raison ? ` : ${r.raison}` : r.code != null ? ` (code ${r.code})` : ""}`}</p> : null}
      <Sortie s={r?.sortie || r?.erreurs} />
      {audit.isError ? <Erreur quoi="Audit" erreur={audit.error} /> : null}
    </Outil>
  );
}

export function ApprobationsSuggerees() {
  const suggest = useMutation({ mutationFn: outilsAgentClient.approbationsSuggerees });
  const r = suggest.data;
  return (
    <Outil titre="Commandes à autoriser"
      texte="L'agent propose des commandes qu'il refait souvent. Rien n'est appliqué, tu décides.">
      <div className="flex items-center gap-3">
        <Bouton disabled={suggest.isPending} onClick={() => suggest.mutate()}>{suggest.isPending ? "Lecture…" : "Voir les suggestions"}</Bouton>
      </div>
      {r && !r.ok ? <p role="alert" className="mt-1.5 text-corps text-[var(--alarm)]">{r.raison ?? r.erreurs ?? "Commande en échec."}</p> : null}
      {r?.ok && !r.sortie?.trim() ? <p className="mt-1.5 text-corps text-hermes-muted">Aucune commande récurrente à proposer.</p> : null}
      <Sortie s={r?.ok ? r.sortie : undefined} />
      {suggest.isError ? <Erreur quoi="Suggestions" erreur={suggest.error} /> : null}
    </Outil>
  );
}

export function RecetteProjet() {
  const projets = useProjects();
  const [chemin, setChemin] = useState("");
  const recette = useMutation({ mutationFn: (c: string) => outilsAgentClient.recetteProjet(c) });
  const liste = (projets.data ?? []).filter((p) => p.root_path);
  const r = recette.data;
  return (
    <Outil titre="Recette d'un projet"
      texte="Trouve comment un projet se construit, se teste et se lance. Rien n'est exécuté.">
      <div className="flex flex-wrap gap-2">
        <select value={chemin} onChange={(e) => setChemin(e.target.value)} aria-label="Projet" className={`${CLASSE_CHAMP} min-w-[180px] flex-1`}>
          <option value="">{projets.isLoading ? "Lecture des projets…" : liste.length ? "Choisir un projet…" : "Aucun projet avec un dossier"}</option>
          {liste.map((p) => <option key={p.id} value={p.root_path ?? ""}>{p.name}</option>)}
        </select>
        <Bouton disabled={!chemin || recette.isPending} onClick={() => recette.mutate(chemin)}>{recette.isPending ? "Lecture…" : "Lancer"}</Bouton>
      </div>
      {projets.isError ? <Erreur quoi="Projets illisibles" erreur={projets.error} /> : null}
      {r && !r.ok ? <p role="alert" className="mt-1.5 text-corps text-[var(--alarm)]">{r.raison ?? r.erreurs ?? "Commande en échec."}</p> : null}
      {r?.ok ? <pre className="b-mono mt-2 max-h-56 overflow-y-auto whitespace-pre-wrap text-petit text-hermes-text">{r.recette ? JSON.stringify(r.recette, null, 1) : r.sortie}</pre> : null}
      {recette.isError ? <Erreur quoi="Recette" erreur={recette.error} /> : null}
    </Outil>
  );
}

/** L'arrêt d'urgence de l'agent (`hermes pause` / `resume`) : retient les
 *  nouveaux travaux (routines, nouveaux tours) sans tuer ce qui tourne. L'état
 *  est lu sur le disque, comme l'agent le lit. */
export function ArretUrgence() {
  const qc = useQueryClient();
  const etat = useQuery({ queryKey: ["agent", "arret-urgence"], queryFn: outilsAgentClient.arretUrgenceEtat, refetchInterval: 10_000 });
  const agir = useMutation({
    mutationFn: (engager: boolean) => outilsAgentClient.arretUrgence(engager, engager ? "arrêt d'urgence demandé depuis la Garde de Hermes OS" : ""),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["agent", "arret-urgence"] }),
  });
  const engage = etat.data?.engage === true;
  return (
    <Outil titre="Arrêt d'urgence" droite={etat.isPending ? "Lecture…" : engage ? "Engagé : l'agent ne prend plus de travail." : "Non engagé."}
      texte={engage ? <>Ce qui tournait finit. {etat.data?.detail}</> : "Empêche l'agent de commencer un travail ou une routine. Ce qui tourne finit."}>
      <div className="flex items-center gap-3">
        {engage ? (
          <Bouton variante="p" disabled={agir.isPending} onClick={() => agir.mutate(false)}>{agir.isPending ? "Reprise…" : "Reprendre"}</Bouton>
        ) : (
          <Bouton variante="a" disabled={agir.isPending} onClick={() => { if (window.confirm("Empêcher l'agent de commencer tout nouveau travail ?")) agir.mutate(true); }}>
            {agir.isPending ? "Arrêt…" : "Engager l'arrêt"}
          </Bouton>
        )}
      </div>
      {agir.data && !agir.data.ok ? <p role="alert" className="mt-1.5 text-corps text-[var(--alarm)]">{agir.data.raison ?? agir.data.erreurs ?? "Commande en échec."}</p> : null}
      {etat.isError ? <Erreur quoi="État illisible" erreur={etat.error} /> : null}
      {agir.isError ? <Erreur quoi="Arrêt d'urgence" erreur={agir.error} /> : null}
    </Outil>
  );
}

/** Ce que l'agent porte : mesuré par le pont (une seule route, le gateway coûte ~6 s à froid). */
export function CePorteLAgent() {
  const vue = useAgentVue();
  const permissions = useAgentPermissions();
  const d = vue.data;
  const actifs = d?.toolsets.elements.filter((t) => t.enabled).length;
  return (
    <section className="border-t border-[var(--line)] pt-4">
      <h3 className="text-[17px] font-semibold text-hermes-text-bright">Ce que l&apos;agent porte</h3>
      {vue.isPending || d?.en_cours ? <Chargement quoi={d?.en_cours ? "L'agent démarre, ses données arrivent" : "Lecture de l'agent, environ 6 secondes"} /> : vue.isError ? <Erreur quoi="Agent illisible" erreur={vue.error} /> : (
        <div data-testid="porte-agent">
          <KV k="Conversations" v={d?.sessions.disponible ? `${d.sessions.total}${d.sessions.tronque ? " et plus" : ""}` : "non mesuré"} />
          <KV k="Outils actifs" v={d?.toolsets.disponible ? `${actifs} sur ${d.toolsets.elements.length}` : "non mesuré"} />
          <KV k="Profils" v={d?.profils.disponible ? d.profils.total : "non mesuré"} />
          <KV k="Sous-agents en cours" v={d?.delegation.disponible ? d.delegation.actifs.length : "non mesuré"} />
          <KV k="Écritures refusées" v={permissions.data ? permissions.data.refus : "non mesuré"} />
        </div>
      )}
    </section>
  );
}
