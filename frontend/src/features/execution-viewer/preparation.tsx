"use client";

import { useState } from "react";
import { CircleHelp, Wand2 } from "lucide-react";
import { Button } from "@/components/ui/card";
import { executionsClient, type PreparationDemande } from "@/services/client";
import type { ModeExecution } from "@/types/execution";

/** Le mode opératoire affiché par l'aide : ce que la préparation range, et
 *  ce que l'opérateur gagne à écrire lui-même. Le même découpage que
 *  `backend/runs/preparation_demande.py`. */
export const MODE_OPERATOIRE: Record<ModeExecution, { titre: string; lignes: string[] }> = {
  mission: {
    titre: "Mission : un travail précis, décomposé puis vérifié",
    lignes: [
      "Première ligne : l'objectif en une phrase — ce qui doit exister à la fin.",
      "Contexte : ce que l'agent doit savoir (fichiers, existant, public visé).",
      "Étapes numérotées (facultatif) : sinon le planificateur décompose.",
      "Contraintes : « ne pas… », « uniquement… », « garder… ».",
      "Critères de réussite : ce qui prouvera la réussite (fichier, test, comportement).",
      "Validation : ajoutée d'office — vérifier sur le disque, lancer les tests.",
    ],
  },
  objectif: {
    titre: "Objectif : l'agent planifie et avance seul, dans un cadre",
    lignes: [
      "Première ligne : le but, et à quoi on reconnaîtra qu'il est atteint.",
      "Périmètre d'autonomie : le projet seulement ; hors périmètre = approbation.",
      "Stratégie : lire l'existant, avancer par étapes vérifiables.",
      "Gestion des erreurs : cause établie sur les faits, deux reprises au plus.",
      "Conditions d'arrêt : critères vérifiés, budget atteint, ou blocage expliqué.",
      "Vérification du résultat : tes critères, contrôlés sur le disque.",
    ],
  },
};

/** « Structurer » range la demande dans le gabarit du mode et la montre :
 *  rien n'est réécrit d'office, l'opérateur applique ou non. */
export function PreparationDemandeBarre({ mode, texte, projetId, onAppliquer }: {
  mode: ModeExecution;
  texte: string;
  projetId: string;
  onAppliquer: (texte: string) => void;
}) {
  const [aide, setAide] = useState(false);
  const [proposition, setProposition] = useState<PreparationDemande | null>(null);
  const [edition, setEdition] = useState("");
  const [etat, setEtat] = useState<"repos" | "envoi" | "erreur">("repos");
  const [erreur, setErreur] = useState("");
  const guide = MODE_OPERATOIRE[mode];

  const structurer = async () => {
    setEtat("envoi");
    setErreur("");
    try {
      const p = await executionsClient.preparer({ mode, texte, projet_id: projetId || undefined });
      setProposition(p);
      setEdition(p.texte);
      setEtat("repos");
    } catch (e) {
      setEtat("erreur");
      setErreur(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="sm" icon={<Wand2 size={11} />} disabled={!texte.trim() || etat === "envoi"}
          onClick={structurer}>
          {etat === "envoi" ? "Préparation…" : "Structurer la demande"}
        </Button>
        <span className="relative">
          <button type="button" aria-label="Mode opératoire" aria-expanded={aide}
            onClick={() => setAide((v) => !v)} onMouseEnter={() => setAide(true)} onMouseLeave={() => setAide(false)}
            className="text-hermes-muted hover:text-hermes-sodium">
            <CircleHelp size={14} />
          </button>
          {aide && (
            <div role="tooltip" className="absolute left-0 top-5 z-20 w-[360px] border border-hermes-border bg-hermes-card p-3 shadow-panel">
              <div className="mb-1 text-petit font-semibold text-hermes-text">{guide.titre}</div>
              <ul className="space-y-0.5 text-mini text-hermes-muted">
                {guide.lignes.map((l) => <li key={l}>· {l}</li>)}
              </ul>
            </div>
          )}
        </span>
      </div>
      {etat === "erreur" && <p className="text-petit text-hermes-alarm">{erreur}</p>}
      {proposition && (
        <div data-testid="proposition-preparee" className="space-y-2 border border-hermes-sodium/30 bg-hermes-sodium/[0.04] p-2">
          <div className="text-mini font-mono libelle text-hermes-muted">
            Proposition {mode === "mission" ? "de mission" : "d'objectif"} — modifiable, appliquée seulement sur ta demande
          </div>
          <textarea aria-label="Demande préparée" value={edition} onChange={(e) => setEdition(e.target.value)}
            rows={Math.min(18, edition.split("\n").length + 1)}
            className="w-full bg-hermes-elevated/60 border border-hermes-border px-3 py-2 font-mono text-petit text-hermes-text focus:outline-none" />
          {proposition.manques.length > 0 && (
            <ul data-testid="manques" className="space-y-0.5 text-mini text-hermes-amber">
              {proposition.manques.map((m) => <li key={m}>! {m}</li>)}
            </ul>
          )}
          <div className="flex gap-2">
            <Button variant="primary" size="sm" onClick={() => { onAppliquer(edition); setProposition(null); }}>
              Appliquer
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setProposition(null)}>Garder l&apos;original</Button>
          </div>
        </div>
      )}
    </div>
  );
}
