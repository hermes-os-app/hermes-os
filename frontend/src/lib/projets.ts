import type { ProjectDTO } from "@/services/client";

/** Un projet créé par un banc ou un essai de la Factory. Le 2026-12-23, 8 des 9 projets proposés en étaient : le vrai se
 *  cherchait parmi eux dans chaque menu. Rien n'est effacé, Réglages permet de les revoir. */
export function estEssai(p: Pick<ProjectDTO, "root_path">): boolean {
  return /\/(qualif\/artefacts|essais-factory)\//.test(p.root_path ?? "");
}
