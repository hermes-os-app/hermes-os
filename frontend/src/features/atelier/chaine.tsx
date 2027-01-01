"use client";

import { Pt } from "@/components/braise";
import { LIBELLE_ETAT, duree, etapeDe, interventionCourante, type ModelePrevu, type OccupationStation } from "@/features/factory/modele";
import { nomModele } from "@/lib/noms";
import type { DetailTravailFactory } from "@/services/client";
import { nomRole } from "./noms";

/** Sous une étape, la fenêtre de contexte n'apprend rien et coupait le nom : « Qwen 3.8 Flash … ». */
const nomCourt = (tag: string) => nomModele(tag).replace(/ · .*$/, "");

/** Résumé des modèles d'une étape : les distincts d'abord ; le détail rôle par rôle est en infobulle. */
function resumeModeles(prevus: ModelePrevu[]): { texte: string; charge: boolean; titre: string } {
  const titre = prevus.map((p) => `${nomRole(p.role)} : ${p.modele ?? "aucun modèle"}${p.charge ? " (chargé)" : ""}`).join("\n");
  const distincts = [...new Set(prevus.map((p) => p.modele).filter((m): m is string => !!m))];
  if (!distincts.length) return { texte: prevus.length ? "aucun modèle" : "", charge: false, titre };
  return { texte: distincts.length > 1 ? `${nomCourt(distincts[0])} +${distincts.length - 1}` : nomCourt(distincts[0]), charge: prevus.some((p) => p.charge), titre };
}

/** La chaîne des six stations : une ligne, un losange par étape. La braise marque l'étape où quelque chose tourne,
 *  l'alarme celle où un travail est bloqué ; une étape vide reste cendre. Un clic ouvre le premier travail de l'étape. */
export function ChaineStations({ stations, modeles, detail, onChoisir }: {
  stations: OccupationStation[];
  modeles?: Record<string, ModelePrevu[]>;
  detail?: DetailTravailFactory;
  onChoisir: (id: string) => void;
}) {
  const suivie = detail ? etapeDe(detail) : null;
  const courante = detail ? interventionCourante(detail.interventions) : null;
  return (
    <nav aria-label="Chaîne de production" className="chantier-chaine relative pt-7">
      <div className="chantier-fil absolute left-0 right-0 top-[34px] h-px bg-hermes-border" aria-hidden />
      <ol className="relative grid" style={{ gridTemplateColumns: `repeat(${stations.length}, minmax(0, 1fr))` }}>
        {stations.map((s, i) => {
          const bloques = s.travaux.filter((t) => t.bloque).length;
          const vivant = s.travaux.some((t) => t.enCours) || suivie === i;
          const attente = s.travaux.some((t) => t.attente);
          const prevus = resumeModeles(modeles?.[s.id] ?? []);
          return (
            <li key={s.id} className="relative min-w-0">
              <button type="button" disabled={!s.travaux.length} onClick={() => s.travaux[0] && onChoisir(s.travaux[0].id)}
                aria-current={suivie === i ? "step" : undefined}
                className="flex w-full flex-col items-center gap-2 disabled:cursor-default"
                title={`${s.label}${s.travaux.length ? ` : ${s.travaux.map((t) => t.titre).join(", ")}` : " : vide"}${prevus.titre ? `\n${prevus.titre}` : ""}`}>
                {bloques > 0 && (
                  <span className="absolute -top-6 bg-hermes-alarm px-1.5 py-0.5 b-mono text-petit font-bold text-hermes-bg-deep">× {bloques}</span>
                )}
                <span aria-hidden className={`block h-3 w-3 rotate-45 border-2 bg-hermes-bg-deep ${
                  bloques ? "border-hermes-alarm bg-hermes-alarm" : vivant ? "border-hermes-sodium bg-hermes-sodium"
                    : attente ? "border-hermes-gold" : s.travaux.length ? "border-hermes-text" : "border-hermes-border"}`} />
                <span className={`b-etiquette max-w-full !text-petit text-balance text-center leading-tight ${vivant || bloques ? "!text-hermes-text-bright" : ""}`} >{s.label}</span>
                <span className="max-w-full text-balance text-center text-petit leading-tight text-hermes-muted">
                  {suivie === i && courante
                    ? `${nomRole(courante.role)}${courante.fin == null ? ` · ${duree(courante.debut, null)}` : ""}`
                    : prevus.texte ? <>{prevus.charge ? "● " : "○ "}{prevus.texte}</> : ""}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <p className="mt-2 text-center text-corps text-hermes-muted">● modèle déjà chargé · ○ se chargera au besoin</p>
    </nav>
  );
}

/** Une ligne d'état à la Braise, utilisée dans l'en-tête du Chantier. */
export function Compteur({ n, label, etat }: { n: number | null; label: string; etat?: "v" | "a" }) {
  return (
    <span className="inline-flex items-center gap-2 text-corps text-hermes-muted">
      <Pt etat={n ? etat : undefined} />
      {label} <b className={`text-corps font-semibold ${n ? (etat === "a" ? "text-hermes-alarm" : "text-hermes-text-bright") : "text-hermes-muted"}`}>{n ?? "non mesuré"}</b>
    </span>
  );
}

export { LIBELLE_ETAT };
