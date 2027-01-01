import type { TravailFactory } from "@/services/client";
import { estEssai } from "@/lib/projets";
import { nomModele, pluriel } from "@/lib/noms";
import { LIBELLE_BLOCAGE } from "@/features/factory/modele";
import { nomRole, phraseClaire } from "./noms";

/** Pourquoi un travail attend, en une phrase, et comment ranger ceux qui se ressemblent.
 *
 *  Le 2026-12-23, « T'attend » annonçait 18 décisions : 18 essais de banc aux noms identiques, sans raison lisible
 *  (« increment_en_echec · t1-1 (…) : échecs répétés — .FF. »). Aucun ne demandait vraiment une décision. */

export const estArchive = (t: TravailFactory): boolean => t.archive === true;
/** Un travail lancé par un banc : son dossier est celui des essais, jamais un projet de l'opérateur. */
export const estTravailEssai = (t: Pick<TravailFactory, "workspace">): boolean => estEssai({ root_path: `${t.workspace ?? ""}/` });

/** Il montre son plan ou pose une question : rien n'est écrit tant que l'opérateur n'a pas répondu. */
export const attendLePlan = (t: Pick<TravailFactory, "statut" | "raison_blocage">): boolean =>
  t.statut === "PAUSED" && (t.raison_blocage === "plan_a_valider" || t.raison_blocage === "questions");

const court = (s: string, n = 150) => {
  const une = s.replace(/\s+/g, " ").trim();
  if (une.length <= n) return une;
  const coupe = une.slice(0, n);
  return `${coupe.slice(0, Math.max(coupe.lastIndexOf(" "), n - 20)).replace(/[\s,;:.(–—-]+$/, "")}…`;
};
const avecPoint = (s: string) => (/[.!?…]$/.test(s) ? s : `${s}.`);
const enPhrase = (noms: string[]) => (noms.length < 2 ? noms[0] ?? "" : `${noms.slice(0, -1).join(", ")} et ${noms[noms.length - 1]}`);
const roleCite = (d: string) => d.match(/\b([A-Z]{2,}(?:_[A-Z]+)+)\b/)?.[1] ?? null;

/** La raison d'un blocage en une phrase. Le détail technique reste dans « Détails », jamais perdu. */
export function raisonDeBlocage(t: Pick<TravailFactory, "raison_blocage" | "detail_blocage">): string {
  const d = (t.detail_blocage ?? "").trim();
  const role = roleCite(d);
  const etape = role ? `L'étape « ${nomRole(role)} »` : "Une étape";
  switch (t.raison_blocage) {
    case "service_indisponible": {
      const min = d.match(/n'a pas rendu en (\d+) min/)?.[1];
      return min ? `${etape} n'a rien rendu en ${pluriel(Number(min), "minute")}.` : avecPoint(`${etape} n'a pas pu s'exécuter${d ? ` : ${court(phraseClaire(d))}` : ""}`);
    }
    case "increment_en_echec": {
      const tache = d.match(/^\S+\s+\((.+?)(?:\s+\(\d+\/\d+\))?\)\s*:/)?.[1];
      const quoi = tache ? `La tâche « ${court(tache, 70)} »` : "Une tâche";
      const tests = d.match(/\((\d+) verts?, (\d+) rouges?\)/);
      if (tests) return `${quoi} échoue encore après plusieurs essais : ${tests[2]} ${Number(tests[2]) > 1 ? "tests ratés" : "test raté"} sur ${Number(tests[1]) + Number(tests[2])}.`;
      if (/no file was created/i.test(d)) return `${quoi} n'a écrit aucun fichier, alors que l'agent annonçait un succès.`;
      return `${quoi} échoue encore après plusieurs essais.`;
    }
    case "verdict_invalide": {
      const roles = [...d.matchAll(/\b([A-Z]{2,}(?:_[A-Z]+)+)\b/g)].map((m) => nomRole(m[1]).toLowerCase());
      if (!roles.length) return "Une revue n'a pas rendu d'avis lisible.";
      const sujet = enPhrase(roles.map((r) => (r.startsWith("revue") ? `la ${r}` : `l'étape « ${r} »`)));
      return `${sujet[0].toUpperCase()}${sujet.slice(1)} ${roles.length > 1 ? "n'ont" : "n'a"} pas rendu d'avis lisible.`;
    }
    case "reprises_epuisees": {
      const n = d.match(/^(\d+) reprise/)?.[1];
      const quoi = d.replace(/^\d+ reprise\(s\) épuisée\(s\)\s*;?\s*/, "").replace(/^CHANGES ouverts\s*:\s*/, "");
      return avecPoint(`Un défaut reste après ${n ? pluriel(Number(n), "réparation") : "toutes les réparations"}${quoi ? ` : ${court(phraseClaire(quoi))}` : ""}`);
    }
    case "sans_progression": {
      const min = d.match(/depuis (\d+) min/)?.[1];
      return `${etape} n'a plus écrit aucun fichier${min ? ` pendant ${pluriel(Number(min), "minute")}` : ""} : Hermes l'a arrêtée.`;
    }
    case "information":
      return avecPoint(`Il manque une information${d ? ` : ${court(phraseClaire(d.replace(/^[A-Z_]+\s*:\s*/, "")))}` : ""}`);
    case "ecriture_interdite": {
      const fichier = d.match(/a changé\s*:\s*(.+)$/)?.[1];
      return `${etape} devait seulement lire, mais elle a écrit${fichier ? ` ${court(fichier, 60)}` : " dans le projet"}.`;
    }
    case "ressource": {
      const modele = d.match(/pour '([^']+)'/)?.[1];
      const manque = /\bRAM\b/.test(d) && !/VRAM/.test(d) ? "pas assez de mémoire vive" : /VRAM/.test(d) ? "pas assez de place sur la carte graphique" : "la machine était occupée";
      return `En attente de ressource : ${manque}${modele ? ` pour ${nomModele(modele)}` : ""}. Hermes réessaie toutes les 5 minutes.`;
    }
    case "plan_a_valider":
      return "Son plan est prêt. Il attend ton accord avant de coder.";
    case "questions":
      return avecPoint(`Une question avant de coder${d ? ` : ${court(phraseClaire(d))}` : ""}`);
    default: {
      const libelle = LIBELLE_BLOCAGE[t.raison_blocage] ?? (t.raison_blocage ? t.raison_blocage.replace(/_/g, " ") : "raison non précisée");
      return avecPoint(`${libelle[0].toUpperCase()}${libelle.slice(1)}${d ? ` : ${court(phraseClaire(d))}` : ""}`);
    }
  }
}

export interface GroupeEssais { titre: string; travaux: TravailFactory[] }

/** Ce qui attend l'opérateur, séparé des essais de banc ; ces derniers se rangent par nom, les plus nombreux d'abord. */
export function rangerAttente(travaux: TravailFactory[]): { aDecider: TravailFactory[]; essais: TravailFactory[]; groupes: GroupeEssais[] } {
  const attente = travaux.filter((t) => (t.statut === "WAITING_APPROVAL" || t.statut === "BLOCKED" || attendLePlan(t)) && !estArchive(t));
  // Un essai qui demande un accord reste une vraie décision : seul un essai bloqué est du rangement.
  const essais = attente.filter((t) => t.statut === "BLOCKED" && estTravailEssai(t));
  const parTitre = new Map<string, TravailFactory[]>();
  for (const t of essais) parTitre.set(t.titre, [...(parTitre.get(t.titre) ?? []), t]);
  return {
    aDecider: attente.filter((t) => !essais.includes(t)),
    essais,
    groupes: [...parTitre].map(([titre, l]) => ({ titre, travaux: l.sort((a, b) => b.modifie_le - a.modifie_le) }))
      .sort((a, b) => b.travaux.length - a.travaux.length),
  };
}
