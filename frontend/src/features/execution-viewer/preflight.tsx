"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/card";
import { ProjectPicker } from "@/components/project-picker";
import { useProjects } from "@/hooks/use-api";
import { useCreerExecution, usePolitiqueExecution } from "@/hooks/use-executions";
import { plannerClient, systemClient } from "@/services/client";
import type { ModeExecution, ProjectionExecution } from "@/types/execution";
import { PreparationDemandeBarre } from "./preparation";
import { RoutageExecution, type ChoixRoutage } from "./routage";

/** Le plafond du backend (`pieces_jointes.MAX_OCTETS`, `MAX_IMAGES`),
 *  vérifié ici pour refuser avant d'encoder dix photos en base64. */
const MAX_OCTETS_IMAGE = 10 * 1024 * 1024;
const MAX_IMAGES = 12;

interface ImageChoisie {
  nom: string;
  donnees_b64: string; // URI data: — sert aussi d'aperçu
  octets: number;
}

function lireImage(f: File): Promise<ImageChoisie> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve({ nom: f.name, donnees_b64: String(r.result), octets: f.size });
    r.onerror = () => reject(new Error(`${f.name} illisible`));
    r.readAsDataURL(f);
  });
}

/** Avant de lancer : la demande, le projet, et ce qui gouvernera
 *  réellement l'exécution. La politique est **lue** — aucun réglage ici
 *  qu'aucun chemin du backend ne lirait. */
export function Preflight({
  mode,
  onCree,
  onAnnuler,
  sansTitre = false,
}: {
  mode: ModeExecution;
  onCree: (p: ProjectionExecution) => void;
  onAnnuler: () => void;
  /** L'écran hôte (Atelier › Commande) porte déjà le titre et le choix de l'ampleur. */
  sansTitre?: boolean;
}) {
  const [texte, setTexte] = useState("");
  const [titre, setTitre] = useState("");
  const [projet, setProjet] = useState("");
  const [modele, setModele] = useState("");
  const [budgetMin, setBudgetMin] = useState("");
  const [images, setImages] = useState<ImageChoisie[]>([]);
  const [erreurImage, setErreurImage] = useState("");
  const [routage, setRoutage] = useState<ChoixRoutage>({ strategie: "", modele: "" });
  const entreeImages = useRef<HTMLInputElement>(null);
  const projets = useProjects();
  const politique = usePolitiqueExecution();
  // Lot 10 : l'état de la machine avant de lancer, relu à chaque projet.
  const diagnostic = useQuery({
    queryKey: ["diagnostic-mission", projet],
    queryFn: () => systemClient.diagnosticMission(projet || undefined),
    staleTime: 15_000,
  });
  const modeles = useQuery({
    queryKey: ["planner", "templates"],
    queryFn: plannerClient.templates,
    staleTime: Infinity,
    enabled: mode === "mission",
  });
  const creer = useCreerExecution();
  const p = politique.data;

  const lancer = () => {
    if (!texte.trim()) return;
    const budget = Number(budgetMin);
    creer.mutate(
      {
        mode,
        texte: texte.trim(),
        titre: titre.trim() || undefined,
        projet_id: projet || undefined,
        modele_id: mode === "mission" ? modele || undefined : undefined,
        budget_s: budget > 0 ? budget * 60 : undefined,
        // Une mission se crée d'abord pour qu'on voie son plan ; un
        // objectif part toujours tout de suite (le backend l'impose).
        demarrer: mode === "objectif",
        images: images.length ? images.map(({ nom, donnees_b64 }) => ({ nom, donnees_b64 })) : undefined,
        routage: routage.strategie || routage.modele ? routage : undefined,
      },
      { onSuccess: onCree },
    );
  };

  const ajouterImages = async (fichiers: File[]) => {
    setErreurImage("");
    const retenues: ImageChoisie[] = [];
    for (const f of fichiers) {
      if (!f.type.startsWith("image/")) { setErreurImage(`${f.name} n'est pas une image`); continue; }
      if (f.size > MAX_OCTETS_IMAGE) { setErreurImage(`${f.name} dépasse 10 Mo`); continue; }
      try { retenues.push(await lireImage(f)); } catch (e) { setErreurImage((e as Error).message); }
    }
    setImages((avant) => {
      const tout = [...avant, ...retenues];
      if (tout.length > MAX_IMAGES) setErreurImage(`${MAX_IMAGES} images au plus`);
      return tout.slice(0, MAX_IMAGES);
    });
  };

  const champ = "w-full bg-hermes-elevated/60 border border-hermes-border px-3 py-2 text-petit text-hermes-text focus:outline-none focus:border-hermes-sodium/60";
  return (
    <div className="space-y-3">
      {!sansTitre && (
        <div className="text-petit font-semibold text-hermes-text">
          {mode === "mission" ? "Nouvelle mission" : "Nouvel objectif"}
        </div>
      )}
      {mode === "mission" && (
        <input className={champ} placeholder="Titre (facultatif)" value={titre} onChange={(e) => setTitre(e.target.value)} />
      )}
      <textarea
        className={`${champ} min-h-[96px]`}
        placeholder={mode === "mission" ? "Que doit accomplir la mission ?" : "Quel objectif poursuivre ?"}
        value={texte}
        onChange={(e) => setTexte(e.target.value)}
      />
      <PreparationDemandeBarre mode={mode} texte={texte} projetId={projet} onAppliquer={setTexte} />
      <div>
        <div className="text-mini font-mono libelle text-hermes-muted mb-1">Projet de travail</div>
        <ProjectPicker projets={projets.data} value={projet} onChange={setProjet} chargement={projets.isLoading} />
      </div>
      {diagnostic.data && (
        <div data-testid="diagnostic-mission" className="space-y-0.5 rounded-md border border-hermes-border/60 p-2">
          <div className="text-mini font-mono libelle text-hermes-muted">Diagnostic de l’environnement</div>
          {diagnostic.data.sondes.map((s) => (
            <div key={s.nom} className="flex items-baseline gap-2 text-petit">
              <span className={s.niveau === "ok" ? "text-hermes-green" : s.niveau === "bloquant" ? "text-hermes-red"
                : "text-hermes-amber"}>{s.niveau === "ok" ? "✓" : s.niveau === "bloquant" ? "✗" : s.niveau === "inconnu" ? "?" : "!"}</span>
              <span className="text-hermes-text">{s.nom}</span>
              <span className="min-w-0 flex-1 truncate text-hermes-muted" title={s.detail}>{s.detail}</span>
            </div>
          ))}
        </div>
      )}
      <div data-testid="images-jointes">
        <div className="flex items-center justify-between mb-1">
          <span className="text-mini font-mono libelle text-hermes-muted">
            Images jointes {images.length > 0 && `(${images.length})`}
          </span>
          <Button variant="ghost" disabled={!projet} onClick={() => entreeImages.current?.click()}>
            + Ajouter des images
          </Button>
          <input
            ref={entreeImages}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            multiple
            hidden
            onChange={(e) => { const f = Array.from(e.target.files ?? []); e.target.value = ""; void ajouterImages(f); }}
          />
        </div>
        {!projet && (
          <p className="text-mini font-mono text-hermes-muted">
            Choisis un projet : les images sont déposées dans son dossier, sous assets/images/.
          </p>
        )}
        {images.length > 0 && (
          <ul className="flex flex-wrap gap-2">
            {images.map((im, i) => (
              <li key={`${im.nom}-${i}`} className="relative border border-hermes-border bg-hermes-elevated/40 p-1 w-[96px]">
                {/* eslint-disable-next-line @next/next/no-img-element -- aperçu local d'un data: URI */}
                <img src={im.donnees_b64} alt={im.nom} className="w-full h-[64px] object-cover" />
                <div className="text-mini font-mono text-hermes-muted truncate" title={im.nom}>{im.nom}</div>
                <button
                  type="button"
                  aria-label={`Retirer ${im.nom}`}
                  onClick={() => setImages((avant) => avant.filter((_, j) => j !== i))}
                  className="absolute top-0 right-0 px-1 text-mini bg-hermes-bg-deep/80 text-hermes-alarm"
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        {images.length > 0 && (
          <p className="text-mini font-mono text-hermes-muted mt-1">
            Hermes Eyes décrit chaque image avant le départ ; l&apos;agent reçoit chemins et descriptions.
          </p>
        )}
        {erreurImage && <p className="text-petit text-hermes-alarm">{erreurImage}</p>}
      </div>
      <div className="grid grid-cols-2 gap-2">
        {mode === "mission" && (
          <label className="text-mini font-mono text-hermes-muted space-y-1">
            <span>Modèle de plan</span>
            <select className={champ} value={modele} onChange={(e) => setModele(e.target.value)}>
              <option value="">Décomposition libre</option>
              {(modeles.data ?? []).map((m) => (
                <option key={m.template_id} value={m.template_id}>
                  {m.name} ({m.task_count} tâches)
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="text-mini font-mono text-hermes-muted space-y-1">
            <span>Budget (min, facultatif)</span>
            <input
              className={champ}
              type="number"
              min={0}
              placeholder={p ? `défaut ${Math.round(p.budget_mission_defaut_s / 60)} min` : "défaut"}
              value={budgetMin}
              onChange={(e) => setBudgetMin(e.target.value)}
            />
        </label>
      </div>
      <RoutageExecution valeur={routage} onChange={setRoutage} />
      {p && (
        <div data-testid="politique" className="text-mini font-mono text-hermes-muted border-t border-hermes-border pt-2 space-y-0.5">
          <div>
            routage : {p.routage === "impose" ? `imposé (${p.modele_impose})` : "automatique"}
            {p.strategie_routage ? ` (${p.strategie_routage})` : ""} ·{" "}
            {p.local_strict ? "local uniquement" : "cloud disponible"} · harnais agent {p.harnais_agent ? "actif" : "inactif"}
          </div>
          <div>
            autonomie : {p.niveau_autonomie ?? "inconnue"} · tour agent ≤ {Math.round(p.budget_tour_agent_s)} s · parallélisme {p.parallelisme}
          </div>
        </div>
      )}
      {creer.error && <p className="text-petit text-hermes-alarm">{(creer.error as Error).message}</p>}
      <div className="flex gap-2">
        <Button variant="primary" disabled={!texte.trim() || creer.isPending} onClick={lancer}>
          {creer.isPending
            ? images.length ? "Analyse des images…" : mode === "mission" ? "Décomposition…" : "Lancement…"
            : mode === "mission" ? "Préparer le plan" : "Lancer l'objectif"}
        </Button>
        <Button variant="ghost" onClick={onAnnuler}>Annuler</Button>
      </div>
    </div>
  );
}
