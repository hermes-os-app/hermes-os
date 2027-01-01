import type { Preuve } from "@/services/api/activites";

/** Le mot de preuve d'un travail fini : le même partout, et toujours écrit. La couleur le répète, elle ne le remplace pas. */
const MOTS: Record<Preuve, readonly [string, string]> = {
  verifie: ["Vérifié", "text-[var(--ok)]"], partiel: ["Vérifié en partie", "text-hermes-text"],
  non_verifie: ["Non vérifié", "text-hermes-muted"], contredit: ["Le contrôle dit non", "text-[var(--alarm)]"],
};

export function MotDePreuve({ preuve }: { preuve: Preuve }) {
  const [mot, ton] = MOTS[preuve];
  return <span className={ton} data-preuve={preuve}>{mot}</span>;
}
