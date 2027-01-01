"use client";

/**
 * Consignes, documents et contexte injecté d'un espace projet (lot 6,
 * 2026-10-14). Ce bloc ne touche à aucun dossier : les documents sont
 * rangés par Hermes OS, et les y déposer ne donne aucune permission de
 * fichier à l'agent. L'aperçu du contexte est calculé par le backend avec
 * la même fonction que l'injection — ce qui s'y lit est ce qui part.
 * Il regroupe aussi ce que le projet rassemble : ses conversations et ses
 * missions, ouvrables d'ici.
 */
import { useCallback, useEffect, useState } from "react";
import { Brain, FileText, Hammer, MessageSquare, Target, Trash2, Upload } from "lucide-react";
import { MotDePreuve } from "@/components/braise/preuve";
import {
  activitesClient, conversationClient, missionsClient, projectsClient, type ActiviteDTO, type ConversationSummaryDTO,
  type DocumentProjetDTO, type ProjectDTO, type RapportContexteProjetDTO,
} from "@/services/client";
import { useCockpitStore } from "@/hooks/use-store";
import { effetNiveau, nomNiveau } from "@/features/garde/garde-noms";
import { AvertissementDocker } from "./terminal-du-projet";

const ETATS: Record<DocumentProjetDTO["etat"], string> = {
  intact: "", absent: "absent du disque", lien_refuse: "remplacé par un lien — refusé",
  hors_dossier: "hors de son dossier — refusé", altere: "modifié depuis le dépôt — non injecté",
};

/** Les états d'une mission, dans la langue de l'interface : le statut brut (`completed`) s'affichait tel quel. */
const STATUTS: Record<string, string> = {
  completed: "finie", failed: "n'a pas abouti", cancelled: "annulée", running: "en cours", paused: "en pause", created: "pas commencée", validated: "prête", ready: "prête",
};

type MissionDuProjet = { id: string; titre: string; statut: string };

/** Le terminal de l'agent pour ce projet. Docker par défaut ; le désactiver le fait
 *  tourner sur la machine, avec une validation humaine par commande (Aegis). */
function TerminalDeConfiance({ project, onModifie }: { project: ProjectDTO; onModifie?: () => void }) {
  const [avertir, setAvertir] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const local = project.terminal_mode === "local_aegis";
  if (project.kind === "documentaire") return null;

  const reactiver = async () => {
    try {
      await projectsClient.setTerminalMode(project.id, "isole");
      setErreur(null);
      onModifie?.();
    } catch (e) {
      setErreur(e instanceof Error ? e.message : "échec");
    }
  };

  return (
    <div className="rounded-md border border-hermes-border/60 p-2 text-mini" data-testid="terminal-de-confiance">
      <div className="flex items-center gap-1.5">
        <span className="text-hermes-muted">Terminal de l&apos;agent</span>
        <span className={`rounded border px-1.5 py-0.5 font-mono libelle ${local ? "border-hermes-amber text-hermes-amber" : "border-hermes-border text-hermes-text"}`}>
          {local ? "machine · sous Aegis" : "isolé · Docker"}
        </span>
        <button onClick={() => (local ? void reactiver() : setAvertir(true))} className="ml-auto text-hermes-muted hover:text-hermes-sodium">
          {local ? "Réactiver Docker" : "Désactiver Docker…"}
        </button>
      </div>
      {local && (
        <p className="mt-1 text-hermes-muted">
          Les commandes tournent sur la machine ; chacune passe par Aegis et ton accord.
          Jamais pour une routine.
        </p>
      )}
      {avertir && <AvertissementDocker project={project} onFermer={() => setAvertir(false)} onModifie={onModifie} />}
      {erreur && <p className="mt-1 text-hermes-alarm">{erreur}</p>}
    </div>
  );
}

/** Ce que l'agent fait sans demander dans ce projet, quand ce n'est pas le niveau général de la Garde. */
function AutonomieDuProjet({ project, onModifie }: { project: ProjectDTO; onModifie?: () => void }) {
  const [erreur, setErreur] = useState<string | null>(null);
  const choisir = async (niveau: string) => {
    try {
      await projectsClient.setAutonomie(project.id, niveau || null);
      setErreur(null);
      onModifie?.();
    } catch (e) {
      setErreur(e instanceof Error ? e.message : "échec");
    }
  };
  return (
    <div className="rounded-md border border-hermes-border/60 p-2 text-mini">
      <label className="flex items-center gap-1.5">
        <span className="text-hermes-muted">Autonomie dans ce projet</span>
        <select className="ml-auto bg-transparent text-hermes-text" value={project.autonomie ?? ""} onChange={(e) => void choisir(e.target.value)}>
          <option value="">Comme dans la Garde</option>
          {(["low", "medium", "high"] as const).map((n) => <option key={n} value={n}>{nomNiveau(n)}</option>)}
        </select>
      </label>
      <p className="mt-1 text-hermes-muted">{project.autonomie ? effetNiveau(project.autonomie) : "Le niveau général s'applique ici."}</p>
      {erreur && <p role="alert" className="mt-1 text-hermes-alarm">{erreur}</p>}
    </div>
  );
}

export function EspaceProjet({ project, onModifie, onOuvrirConversation }: {
  project: ProjectDTO; onModifie?: () => void; onOuvrirConversation?: (id: string) => void;
}) {
  const [instructions, setInstructions] = useState(project.instructions ?? "");
  const [conversations, setConversations] = useState<ConversationSummaryDTO[] | null>(null);
  const [missions, setMissions] = useState<MissionDuProjet[] | null>(null);
  const [travaux, setTravaux] = useState<ActiviteDTO[] | null>(null);
  const [documents, setDocuments] = useState<DocumentProjetDTO[] | null>(null);
  const [rapport, setRapport] = useState<RapportContexteProjetDTO | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const relire = useCallback(async () => {
    try {
      const [d, c] = await Promise.all([projectsClient.documents(project.id), projectsClient.contexte(project.id)]);
      setDocuments(d.documents);
      setRapport(c.rapport);
    } catch {
      setErreur("Documents illisibles.");
    }
  }, [project.id]);

  useEffect(() => { setInstructions(project.instructions ?? ""); void relire(); }, [project.id, project.instructions, relire]);

  useEffect(() => {
    let annule = false;
    // Une liste illisible reste « — », jamais une liste vide qui laisserait
    // croire que le projet n'a rien.
    conversationClient.sessions({ projet: project.id, archivees: "toutes", limit: 20 })
      .then((r) => { if (!annule) setConversations(r.sessions); }).catch(() => {});
    activitesClient.duProjet(project.id)
      .then((r) => { if (!annule && !r.illisibles.length) setTravaux([...r.en_cours, ...r.finies]); }).catch(() => {});
    missionsClient.list()
      .then((ms) => {
        if (annule) return;
        setMissions(ms.filter((m) => (m as unknown as { project_id?: string }).project_id === project.id)
          .map((m) => ({ id: m.id, titre: m.title, statut: String(m.status).toLowerCase() })));
      }).catch(() => {});
    return () => { annule = true; };
  }, [project.id]);

  const ouvrirMission = (id: string) => {
    const store = useCockpitStore.getState();
    store.selectMission(id);
    store.setActiveView("missions");
  };

  const enregistrer = async () => {
    if (instructions === (project.instructions ?? "")) return;
    try {
      await projectsClient.update(project.id, { instructions });
      onModifie?.();
      void relire();
    } catch {
      setErreur("Consignes non enregistrées.");
    }
  };

  const deposer = async (fichiers: FileList | null) => {
    setErreur(null);
    for (const f of Array.from(fichiers ?? [])) {
      try {
        await projectsClient.ajouterDocument(project.id, f.name, await f.text());
      } catch (e) {
        // Le backend dit pourquoi (type, taille, encodage) : on le relaie.
        setErreur(`${f.name} : ${e instanceof Error ? e.message : "refusé"}`);
      }
    }
    void relire();
  };

  return (
    <div className="space-y-2 border-t border-hermes-border/50 pt-2" data-testid="espace-projet">
      <div className="flex items-center gap-1.5 text-mini text-hermes-muted">
        <span className="rounded border border-hermes-border px-1.5 py-0.5 font-mono libelle">{project.kind}</span>
        {project.kind === "documentaire" && <span>sans dossier : consignes et documents seulement</span>}
      </div>
      <TerminalDeConfiance project={project} onModifie={onModifie} />
      <AutonomieDuProjet project={project} onModifie={onModifie} />
      <label className="block text-mini text-hermes-muted">
        Consignes du projet
        <textarea value={instructions} onChange={(e) => setInstructions(e.target.value)} onBlur={() => void enregistrer()}
          rows={3} maxLength={8000} placeholder="Ex. : réponds en français, cite tes sources, style PEP 8…"
          className="mt-1 w-full resize-y rounded-md border border-hermes-border bg-hermes-bg-deep px-2 py-1 text-petit text-hermes-text outline-none focus:border-hermes-sodium" />
      </label>
      <div className="space-y-1">
        {(documents ?? []).map((d) => (
          <div key={d.id} className="flex items-center gap-1.5 text-petit">
            <FileText size={11} className={d.etat === "intact" ? "text-hermes-muted" : "text-hermes-alarm"} />
            <span className="min-w-0 flex-1 truncate text-hermes-text" title={`${d.taille} o`}>{d.nom}</span>
            {d.etat !== "intact" && <span className="text-mini text-hermes-alarm">{ETATS[d.etat]}</span>}
            <button onClick={() => void projectsClient.supprimerDocument(project.id, d.id).then(relire)}
              aria-label={`Retirer ${d.nom}`} className="text-hermes-muted hover:text-hermes-alarm"><Trash2 size={11} /></button>
          </div>
        ))}
        <label className="flex cursor-pointer items-center gap-1.5 text-petit text-hermes-muted hover:text-hermes-sodium">
          <Upload size={11} /> Déposer un document texte (≤ 1 Mo)
          <input type="file" multiple className="hidden" onChange={(e) => void deposer(e.target.files)}
            accept=".md,.txt,.rst,.csv,.json,.yaml,.yml,.toml,.py,.ts,.tsx,.js,.html,.css,.sql,.sh,.xml" />
        </label>
      </div>
      <div className="space-y-1" data-testid="conversations-du-projet">
        <p className="text-mini text-hermes-muted">Conversations{conversations ? ` (${conversations.length})` : " —"}</p>
        {(conversations ?? []).map((c) => (
          <button key={c.session_id} onClick={() => onOuvrirConversation?.(c.session_id)} disabled={!onOuvrirConversation}
            className="flex w-full items-center gap-1.5 text-left text-petit text-hermes-text hover:text-hermes-sodium disabled:hover:text-hermes-text">
            <MessageSquare size={11} className="shrink-0 text-hermes-muted" />
            <span className="min-w-0 flex-1 truncate" translate="no">{c.title_custom || c.title || c.session_id}</span>
          </button>
        ))}
      </div>
      <div className="space-y-1" data-testid="travaux-du-projet">
        <p className="text-mini text-hermes-muted">Travaux de l&apos;Atelier{travaux ? ` (${travaux.length})` : " —"}</p>
        {(travaux ?? []).map((t) => (
          <button key={t.id} onClick={() => useCockpitStore.getState().setActiveView(t.vue, t.onglet)} title={t.detail}
            className="flex w-full items-center gap-1.5 text-left text-petit text-hermes-text hover:text-hermes-sodium">
            <Hammer size={11} className="shrink-0 text-hermes-muted" />
            <span className="min-w-0 flex-1 truncate" translate="no">{t.titre}</span>
            <span className="text-mini text-hermes-muted">{t.preuve ? <MotDePreuve preuve={t.preuve} /> : t.etat === "en_cours" ? "en cours" : t.detail}</span>
          </button>
        ))}
      </div>
      <div className="space-y-1" data-testid="missions-du-projet">
        <p className="text-mini text-hermes-muted">Missions{missions ? ` (${missions.length})` : " —"}</p>
        {(missions ?? []).map((m) => (
          <button key={m.id} onClick={() => ouvrirMission(m.id)}
            className="flex w-full items-center gap-1.5 text-left text-petit text-hermes-text hover:text-hermes-sodium">
            <Target size={11} className="shrink-0 text-hermes-muted" />
            <span className="min-w-0 flex-1 truncate" translate="no">{m.titre}</span>
            <span className="font-mono text-mini text-hermes-muted">{STATUTS[m.statut] ?? m.statut}</span>
          </button>
        ))}
      </div>
      <button onClick={() => useCockpitStore.getState().setActiveView("memory")} className="flex items-center gap-1.5 text-petit text-hermes-muted hover:text-hermes-sodium">
        <Brain size={11} /> Ce que Hermes OS a retenu
      </button>
      {erreur && <p className="text-petit text-hermes-alarm">{erreur}</p>}
      {rapport && !rapport.erreur && (
        <p className="text-mini text-hermes-muted" data-testid="rapport-contexte-projet">
          {rapport.injecte_car
            ? `Injecté dans chaque conversation liée : ${rapport.injecte_car} car. sur ${rapport.budget_car}`
            : "Rien d'injecté pour l'instant."}
          {rapport.instructions?.etat === "tronque" ? " · consignes tronquées" : ""}
          {(rapport.documents ?? []).filter((d) => d.etat !== "complet").map((d) => ` · ${d.nom} ${d.etat === "omis" ? `omis (${d.raison})` : "tronqué"}`).join("")}
        </p>
      )}
    </div>
  );
}
