/** Des noms à la place des identifiants, pour l'Atelier et l'Arsenal (2026-12-23).
 *
 *  L'écran montrait « SPEC_WRITER », « resume_fond » ou « increment_en_echec ». L'identifiant exact reste au survol ou dans
 *  « Détails » : c'est lui qu'on cherche dans un journal ou un fichier de réglage. */

const ROLES: Record<string, string> = {
  // Les rôles du système (chat, missions, services).
  swift: "Réponse éclair", standard: "Conversation", standard_qualite: "Rédaction soignée", chat_long: "Longue conversation",
  code: "Code", code_agentic: "Code en autonomie", reasoning: "Raisonnement", reasoning_escalation: "Raisonnement approfondi",
  advanced_analysis: "Analyse avancée", double_check: "Double vérification", orchestrator: "Organisation des missions",
  security: "Sécurité", vision: "Vision", perception: "Repérage dans l'image", ocr: "Lecture de documents",
  embedding: "Recherche par le sens", reranker: "Tri des résultats", resume_fond: "Résumé en arrière-plan", turbo: "Tri rapide",
  // Les rôles de la Factory et ceux de la qualification, qui se recouvrent.
  mission_planning: "Planification", spec_writer: "Spécification", test_designer: "Tests d'acceptation", factory_builder: "Construction",
  code_review: "Revue du code", security_review: "Revue de sécurité", ui_review: "Revue des écrans", ux_review: "Revue du parcours",
  architecture_integration_review: "Revue d'architecture", resource_performance_review: "Revue des performances",
  failure_diagnosis: "Diagnostic", targeted_repair: "Réparation", evidence_audit: "Audit des preuves",
  factory_triage: "Tri des demandes", failure_classification: "Classement des pannes", knowledge_document: "Fiche de connaissance",
};

const lisible = (id: string) => {
  const t = id.replace(/_/g, " ").trim();
  return t ? t[0].toUpperCase() + t.slice(1) : id;
};

/** « SPEC_WRITER », « spec_writer » ou « knowledge_document_v1 » → le nom du métier. Inconnu : l'identifiant, lisible. */
export function nomRole(id: string | null | undefined): string {
  if (!id) return "Aucun rôle";
  const cle = id.toLowerCase().replace(/_v\d+$/, "");
  return ROLES[cle] ?? lisible(id.replace(/_v\d+$/, "").toLowerCase());
}

/** « hermes_eyes » → « Hermes Eyes ». */
export function nomAgent(id: string | null | undefined): string {
  return (id ?? "").split(/[_\s]+/).filter(Boolean).map((m) => (m === "ocr" ? "OCR" : m[0].toUpperCase() + m.slice(1))).join(" ") || "Agent sans nom";
}

const BENCHMARKS: Record<string, string> = {
  llama_perf: "Vitesse", classification_fr: "Classement en français", hermes_toolperf: "Usage des outils", bfcl_v4: "Appels d'outils",
  rappel_paliers: "Mémoire du contexte", swebench_verified: "Corrections de vrais dépôts", mmmu_pro: "Lecture d'images",
  fast_decisions: "Décisions rapides",
};
/** Une épreuve : nom connu, sinon celui du rôle qu'elle mesure (« hos_revue_code »), sinon l'identifiant lisible. */
export function nomEpreuve(id: string): string {
  return BENCHMARKS[id] ?? lisible(id.replace(/^hos_/, ""));
}

/** « [CODE_REVIEW] Module Node » → « Revue du code · Module Node » : l'étiquette que la Factory met devant une mission de rôle. */
export function titreClair(titre: string): string {
  const m = titre.match(/^\[([A-Z][A-Z_]+)\]\s*([\s\S]*)$/);
  return m ? `${nomRole(m[1])} · ${m[2]}` : titre;
}

/** Remplace les identifiants de rôle cités dans une phrase du serveur. */
export function phraseClaire(texte: string): string {
  return texte.replace(/\b[A-Z]{2,}(?:_[A-Z]+)+\b/g, (id) => (ROLES[id.toLowerCase()] ? nomRole(id).toLowerCase() : id));
}

/** Le motif d'un point de reprise : « Software Factory fact_12ab/t2 : tâche réussie » → « Tâche 2 : tâche réussie ».
 *  Le motif exact reste au survol. */
export function motifClair(motif: string | null | undefined): string {
  const brut = (motif ?? "").trim();
  if (!brut) return "Sans motif";
  const factory = brut.match(/^Software Factory\s+fact_\w+(?:\/t(\d+))?\s*:\s*([\s\S]*)$/);
  if (factory) return factory[1] ? `Étape ${factory[1]} du plan : ${factory[2]}` : lisible(factory[2]);
  const avant = brut.match(/^(avant|après) la mission\s*:\s*([\s\S]*)$/i);
  if (avant) return `${avant[1][0].toUpperCase()}${avant[1].slice(1).toLowerCase()} la mission « ${titreClair(avant[2])} »`;
  return phraseClaire(lisible(brut));
}
