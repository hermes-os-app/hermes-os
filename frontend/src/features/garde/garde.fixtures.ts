/** Fixtures des tests de la Garde : la matrice d'Aegis telle que /security/autonomy
 *  la sert (relevée le 2026-10-23, niveau en vigueur « full » par dérogation). */
import type { AutonomyDTO, CategorieAegis } from "@/services/client";

const LIGNES: [string, boolean, boolean, string | null, string][] = [
  ["acquisition_dependances", true, false, "high", "autorise"],
  ["autonomous_goal_execute", true, false, "medium", "autorise"],
  ["cloud_inference", true, false, "high", "autorise"],
  ["data_migration", true, true, null, "humain"],
  ["deployment", true, true, null, "humain"],
  ["desktop_preference", true, false, "medium", "autorise"],
  ["desktop_read", false, false, null, "autorise"],
  ["envoi_cloud", true, true, null, "humain"],
  ["file_copy", true, false, "medium", "autorise"],
  ["file_delete", true, true, null, "humain"],
  ["file_move", true, true, null, "humain"],
  ["file_read", false, false, null, "autorise"],
  ["file_write", true, false, "medium", "autorise"],
  ["git_critical", true, true, null, "humain"],
  ["git_operation", true, false, "medium", "autorise"],
  ["mission_execute", true, false, "medium", "autorise"],
  ["network_call", true, false, "high", "autorise"],
  ["network_major", true, true, null, "humain"],
  ["omarchy_read", false, false, null, "autorise"],
  ["omarchy_write", true, true, null, "humain"],
  ["amelioration_autonome", true, true, null, "humain"],
  ["reglage_appris", true, true, null, "humain"],
  ["routine_agent", true, true, null, "humain"],
  ["secret_modification", true, true, null, "humain"],
  ["skill_candidate", true, true, null, "humain"],
  ["skill_install", true, true, null, "humain"],
  ["skill_sign", true, true, null, "humain"],
  ["sortie_etiquetee", true, true, null, "humain"],
  ["system_command", true, true, null, "humain"],
  ["system_config", true, true, null, "humain"],
  ["verification_run", true, false, "medium", "autorise"],
  ["web_search", true, false, "medium", "autorise"],
];

export const CATEGORIES: CategorieAegis[] = LIGNES.map(([nom, mutating, mandatory_validation, min, effet_courant]) => ({
  nom, mutating, path_based: false, mandatory_validation, min_autonomy_for_auto_allow: min, effet_courant,
}));

export const AUTONOMIE: AutonomyDTO = {
  level: "full", overridden: true,
  levels: [
    { name: "low", effect: "Tout ce qui modifie demande une validation humaine." },
    { name: "medium", effect: "L'écriture, la copie et les vérifications passent seules ; suppression, déplacement et secrets restent à valider." },
    { name: "high", effect: "Tout passe seul, sauf la liste « toujours à toi »." },
    { name: "full", effect: "Comme « high ». La liste « toujours à toi » te demande encore, à tous les niveaux." },
  ],
  always_validated: CATEGORIES.filter((c) => c.mandatory_validation).map((c) => c.nom),
  categories: CATEGORIES,
};
