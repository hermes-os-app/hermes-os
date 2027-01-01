"use client";

/**
 * Où tourne le terminal de l'agent, et l'interrupteur pour en changer.
 *
 * Présent dans l'en-tête du chat : le réglage vivait au fond du panneau projet,
 * alors que c'est en créant quelque chose qu'on tombe sur les limites de Docker
 * (pas de `npm install` hors liste, rien hors du dossier). L'isolation ne se lève
 * qu'après l'avertissement, et la session d'agent se relance au tour suivant.
 */
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Box, TerminalSquare, TriangleAlert } from "lucide-react";
import { useProjetLie } from "@/hooks/use-projet-lie";
import { projectsClient, type ProjectDTO } from "@/services/client";

export function AvertissementDocker({ project, onFermer, onModifie }: {
  project: ProjectDTO; onFermer: () => void; onModifie?: () => void;
}) {
  const [erreur, setErreur] = useState<string | null>(null);
  const desactiver = async () => {
    try {
      await projectsClient.setTerminalMode(project.id, "local_aegis", project.name);
      onModifie?.();
      onFermer();
    } catch (e) {
      setErreur(e instanceof Error ? e.message : "échec");
    }
  };
  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm" onClick={onFermer}>
      <div role="alertdialog" aria-label="Désactiver Docker" onClick={(e) => e.stopPropagation()}
        className="w-[480px] rounded-2xl border border-hermes-amber/60 bg-hermes-card p-4 shadow-2xl">
        <h3 className="mb-2 flex items-center gap-2 text-lu font-medium text-hermes-text-bright">
          <TriangleAlert size={15} className="text-hermes-amber" /> Désactiver Docker pour « {project.name} » ?
        </h3>
        <ul className="mb-3 list-disc space-y-1 pl-4 text-petit text-hermes-text">
          <li>L&apos;agent travaillera directement sur ta machine, sans conteneur.</li>
          <li>Il aura accès à tes fichiers et au réseau, au-delà du dossier du projet.</li>
          <li>Chaque commande attendra ton accord : une commande approuvée n&apos;est plus isolée.</li>
          <li>Une commande sans réponse de ta part échoue.</li>
        </ul>
        <p className="mb-3 text-petit text-hermes-muted">
          Ce réglage ne vaut que pour ce projet, jamais pour une routine. Il s&apos;applique au prochain message.
        </p>
        {erreur && <p className="mb-2 text-petit text-hermes-alarm">{erreur}</p>}
        <div className="flex justify-end gap-2">
          <button onClick={onFermer} className="b-bouton s">Garder Docker</button>
          <button onClick={() => void desactiver()}
            className="rounded-md border border-hermes-amber px-2.5 py-1 text-petit text-hermes-amber hover:bg-hermes-amber/10">
            Désactiver Docker
          </button>
        </div>
      </div>
    </div>
  );
}

/** La pastille de l'en-tête : rien sans projet à dossier, l'agent n'a alors pas de terminal à régler. */
export function InterrupteurTerminal({ sessionId }: { sessionId: string | null }) {
  const client = useQueryClient();
  const [avertir, setAvertir] = useState(false);
  const { projet: project } = useProjetLie(sessionId);
  if (!project || project.kind === "documentaire") return null;

  const relire = () => void client.invalidateQueries({ queryKey: ["projects"] });
  const local = project.terminal_mode === "local_aegis";
  const reactiver = async () => {
    await projectsClient.setTerminalMode(project.id, "isole");
    relire();
  };
  return (
    <>
      <button data-testid="interrupteur-terminal"
        onClick={() => (local ? void reactiver() : setAvertir(true))}
        title={local ? "Docker désactivé : chaque commande attend ton accord. Cliquer pour le réactiver."
          : "L'agent travaille dans Docker. Cliquer pour le désactiver sur ce projet."}
        className={`b-bouton s ${local ? "!border-hermes-amber !text-hermes-amber" : ""}`}>
        {local ? <TerminalSquare size={12} /> : <Box size={12} />}
        {local ? "Sur la machine" : "Docker"}
      </button>
      {avertir && <AvertissementDocker project={project} onFermer={() => setAvertir(false)} onModifie={relire} />}
    </>
  );
}
