"use client";

import type { ProjectDTO } from "@/services/client";

/** Pourquoi un projet ne peut pas être choisi, ou `null` s'il le peut.
 *
 *  Le backend refuse (422) tout projet qui n'est pas actif **et** validé :
 *  un projet non validé ne donne à la mission aucun outil de fichier, et la
 *  laisserait « réussir » au-dessus d'un dossier intact. On le montre quand
 *  même, avec la raison — un projet qui disparaît de la liste sans
 *  explication fait chercher un bug qui n'existe pas. */
export function raisonIndisponible(p: ProjectDTO): string | null {
  if (p.status !== "active") return `projet ${p.status || "inactif"}`;
  if (p.validation_status === "invalid")
    return `validation échouée${p.validation_detail ? ` — ${p.validation_detail}` : ""}`;
  if (p.validation_status !== "valid") return "jamais validé — à valider dans Projets";
  return null;
}

/** Le Projet de travail d'une exécution — le `Project` canonique, et rien
 *  d'autre. Remplace les quatre champs libres (dossier, dépôt, branche,
 *  identifiant) qui pouvaient se contredire. */
export function ProjectPicker({
  projets,
  value,
  onChange,
  chargement = false,
}: {
  projets: ProjectDTO[] | undefined;
  value: string;
  onChange: (id: string) => void;
  chargement?: boolean;
}) {
  const liste = projets ?? [];
  return (
    <div role="radiogroup" aria-label="Projet de travail" className="space-y-1.5">
      <Option
        choisi={value === ""}
        onClick={() => onChange("")}
        titre="Aucun projet"
        detail="pas d'accès aux fichiers — l'exécution ne peut rien écrire"
      />
      {chargement && liste.length === 0 && (
        <p className="text-petit font-mono text-hermes-muted px-2">chargement des projets…</p>
      )}
      {liste.map((p) => {
        const raison = raisonIndisponible(p);
        return (
          <Option
            key={p.id}
            choisi={value === p.id}
            desactive={raison !== null}
            onClick={() => raison === null && onChange(p.id)}
            titre={p.name}
            detail={[p.root_path, p.repository, p.branch && `branche ${p.branch}`].filter(Boolean).join(" · ") || "aucun dossier"}
            etat={raison ?? "validé"}
            etatOk={raison === null}
          />
        );
      })}
    </div>
  );
}

function Option({
  choisi,
  desactive = false,
  onClick,
  titre,
  detail,
  etat,
  etatOk,
}: {
  choisi: boolean;
  desactive?: boolean;
  onClick: () => void;
  titre: string;
  detail: string;
  etat?: string;
  etatOk?: boolean;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={choisi}
      aria-disabled={desactive}
      disabled={desactive}
      onClick={onClick}
      className={`w-full text-left px-3 py-2 border clip-corner-sm transition-colors
        ${choisi ? "border-hermes-sodium/60 bg-hermes-sodium/[0.07]" : "border-hermes-border bg-hermes-elevated/40"}
        ${desactive ? "opacity-50 cursor-not-allowed" : "hover:border-hermes-sodium/40"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-petit font-semibold text-hermes-text truncate">{titre}</span>
        {etat && (
          <span className={`text-mini font-mono shrink-0 ${etatOk ? "text-hermes-arc" : "text-hermes-gold"}`}>
            {etat}
          </span>
        )}
      </div>
      <div className="text-mini font-mono text-hermes-muted truncate">{detail}</div>
    </button>
  );
}
