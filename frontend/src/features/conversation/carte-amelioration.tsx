"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { Bouton } from "@/components/braise";
import { ameliorationsClient, type AmeliorationDTO } from "@/services/api/ameliorations";
import { pluriel } from "@/lib/noms";
import { Bloc } from "./rendu-outils";

const ETATS: Record<AmeliorationDTO["etat"], [string, string]> = {
  chantier: ["En chantier, dans une copie", "text-hermes-cyan"], essai: ["Essai en cours", "text-hermes-cyan"], installation: ["Installation", "text-hermes-cyan"],
  installee: ["Installée", "text-hermes-green"], refusee: ["Pas installée", "text-hermes-red"], annulation: ["Retour en arrière", "text-hermes-cyan"],
  annulee: ["Retirée", "text-hermes-muted"], abandonnee: ["Mise de côté", "text-hermes-muted"],
};
const BOUGE = new Set(["chantier", "essai", "installation", "annulation"]);

/** Un changement de Hermes OS par l'assistant (2026-12-24) : ce qui change, et la décision. Le clic d'ici est l'accord. */
export function CarteAmelioration({ id, titre }: { id: string; titre: string }) {
  const cache = useQueryClient();
  const cle = ["amelioration", id];
  const [detail, setDetail] = useState(false);
  const [sur, setSur] = useState(false);
  const { data: a, isError } = useQuery({
    queryKey: cle, queryFn: () => ameliorationsClient.voir(id),
    // Hermes OS redémarre pendant l'installation : une panne de quelques secondes n'est pas une nouvelle à annoncer.
    retry: 8, retryDelay: 5000, refetchInterval: (q) => (!q.state.data || BOUGE.has(q.state.data.etat) ? 6000 : false),
  });
  const agir = useMutation({
    mutationFn: (g: "installer" | "annuler" | "abandonner") => ameliorationsClient[g](id),
    onSettled: () => { setSur(false); void cache.invalidateQueries({ queryKey: cle }); },
  });
  const [etat, couleur] = a ? ETATS[a.etat] : [isError ? "Hermes OS ne répond pas encore" : "Lecture…", "text-hermes-muted"];
  const n = a?.fichiers.length ?? 0;
  const ouverte = a?.etat === "chantier" || a?.etat === "refusee";
  return (
    <div role="group" aria-label={`Amélioration : ${a?.titre ?? titre}`} className="mb-2 rounded-lg border border-hermes-border px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-3">
        <Sparkles size={18} aria-hidden className="shrink-0 text-hermes-muted" />
        <div className="min-w-0 flex-1 basis-48">
          <p className="text-corps text-hermes-text-bright">{a?.titre ?? titre}</p>
          <p className="text-petit" aria-live="polite">
            <span className={couleur}>{etat}</span>
            <span className="text-hermes-muted">{a?.etape ? ` · ${a.etape}` : n ? ` · ${pluriel(n, "fichier changé", "fichiers changés")}` : ""}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {n > 0 && <Bouton variante="f" aria-expanded={detail} onClick={() => setDetail(!detail)}>{detail ? "Replier" : "Voir les changements"}</Bouton>}
          {ouverte && n > 0 && !a?.refus.length && !sur && <Bouton variante="p" onClick={() => setSur(true)}>Essayer et installer</Bouton>}
          {a?.etat === "installee" && !sur && <Bouton variante="f" onClick={() => setSur(true)}>Revenir en arrière</Bouton>}
          {ouverte && !sur && <Bouton variante="f" disabled={agir.isPending} onClick={() => agir.mutate("abandonner")}>Mettre de côté</Bouton>}
        </div>
      </div>
      {sur && a && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p className="min-w-0 flex-1 basis-56 text-petit text-hermes-muted">
            {a.etat === "installee" ? "La version d'avant revient et Hermes OS redémarre."
              : "Toute la suite de tests passe d'abord, environ 15 min. Si elle est verte, Hermes OS redémarre avec le changement, et revient seul en arrière s'il ne répond plus."}
          </p>
          <Bouton variante="p" disabled={agir.isPending} onClick={() => agir.mutate(a.etat === "installee" ? "annuler" : "installer")}>
            {a.etat === "installee" ? "Revenir en arrière" : "Installer"}</Bouton>
          <Bouton variante="f" onClick={() => setSur(false)}>Pas maintenant</Bouton>
        </div>
      )}
      {a?.refus.map((r) => <p key={r} className="mt-1 text-petit text-hermes-amber">Ne s&apos;installe pas d&apos;ici : {r}.</p>)}
      {agir.isError && <p role="alert" className="mt-1 text-petit text-hermes-red">{(agir.error as Error).message}</p>}
      {a?.raison && <p className="mt-1 text-petit text-hermes-red">{a.raison}</p>}
      {a?.raison && a.journal && a.journal !== a.raison && (
        <details className="mt-1 text-petit text-hermes-muted"><summary className="cursor-pointer">Détail de l&apos;échec</summary>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap font-mono">{a.journal}</pre></details>
      )}
      {detail && a && (
        <div className="mt-2">
          <ul className="mb-1 text-petit text-hermes-muted">{a.fichiers.map((f) => <li key={f.chemin} className="truncate"><span className="font-mono">{f.chemin}</span> · {f.etat}</li>)}</ul>
          <Bloc titre="Différences" texte={a.patch} diff />
          {a.patch_tronque && <p className="text-petit text-hermes-muted">Le début seulement : le changement est très long.</p>}
        </div>
      )}
    </div>
  );
}
