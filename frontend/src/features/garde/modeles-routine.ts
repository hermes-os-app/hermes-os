/** Quatre routines prêtes, tirées des modèles de Hermes Agent (`cron/blueprint_catalog.py`). Les autres existent déjà ici sous une
 *  autre forme : briefing, bilan de la semaine, rappels, alerte sur les mails, menus. Un modèle remplit le formulaire ; il ne crée rien. */
export interface ModeleRoutine {
  id: string; titre: string; question: string; exemple: string; heure: string; jours: string;
  nom: (x: string) => string; consigne: (x: string) => string;
}

const SILENCE = "S'il n'y a rien de nouveau depuis ton passage précédent, réponds seulement [SILENT].";

export const MODELES_ROUTINE: ModeleRoutine[] = [
  { id: "veille", titre: "Veille sur un sujet", question: "Quel sujet ?", exemple: "les modèles vidéo qui tournent en local", heure: "07:30", jours: "*",
    nom: (x) => `Veille : ${x}`,
    consigne: (x) => `Cherche sur internet ce qui est nouveau et important sur : ${x}. Écarte ce que tu as déjà envoyé aux passages précédents. Rends au plus cinq lignes en français, chacune avec sa source. ${SILENCE}` },
  { id: "prix", titre: "Surveiller un prix", question: "Quel produit, et à quel prix ?", exemple: "RX 9070 XT, moins de 550 euros", heure: "09:00", jours: "*",
    nom: (x) => `Prix : ${x}`,
    consigne: (x) => `Vérifie sur internet le prix et la disponibilité de : ${x}. Donne le prix tout compris, le vendeur et le lien. Une page illisible n'est pas un changement de prix : dis-le. N'achète rien et ne remplis aucun formulaire. Si la condition n'est pas remplie, réponds seulement [SILENT].` },
  { id: "echeance", titre: "Échéance ou abonnement", question: "Quoi, et quand ?", exemple: "assurance de la voiture, renouvelée le 3 mars", heure: "18:00", jours: "1",
    nom: (x) => `Échéance : ${x}`,
    consigne: (x) => `Échéance à suivre : ${x}. Si elle tombe dans les quatorze prochains jours, écris un seul message court en français qui dit la date, le nombre de jours restants et ce qu'il y a à décider avant. Sinon, réponds seulement [SILENT].` },
  { id: "lecon", titre: "Une leçon par jour", question: "Que veux-tu apprendre ?", exemple: "le montage vidéo", heure: "12:30", jours: "*",
    nom: (x) => `Leçon : ${x}`,
    consigne: (x) => `Enseigne une seule petite leçon sur : ${x}. Continue à partir des leçons précédentes, sans les répéter. Deux courts paragraphes en français avec un exemple concret, puis une question pour vérifier.` },
];
