import { navGroupForView } from "@/components/nav-model";

/** L'aide écrite à la main : elle s'affiche tout de suite, sans modèle ni carte graphique. Le modèle local ne sert qu'à
 *  parler de ce qui est à l'écran à l'instant (`POST /aide/expliquer`). Une phrase par idée, aucun terme sans son sens. */
export interface AideEcran { titre: string; sert: string; gestes: string[]; mots?: [string, string][] }

const VRAM: [string, string] = ["VRAM", "La mémoire de la carte graphique. Un modèle doit y tenir en entier pour répondre vite."];
const AEGIS: [string, string] = ["Aegis", "Le garde de Hermes : il lit chaque action de l'agent et la laisse passer, la refuse ou te demande ton accord."];
const CONTEXTE: [string, string] = ["Contexte, fenêtre", "Ce que le modèle garde sous les yeux pendant qu'il répond. 131 k, c'est environ 250 pages."];
const JETON: [string, string] = ["Jeton (tok/s)", "Un petit morceau de mot. 60 jetons par seconde se lisent sans attendre."];

const PAR_ECRAN: Record<string, AideEcran> = {
  dashboard: {
    titre: "Foyer", sert: "Ce qui t'attend, ce qui tourne et ce qui s'est passé cette nuit, sur une seule page.",
    gestes: ["Commence par « Ce qui t'attend » : ce sont les décisions que personne ne prend à ta place.", "Un clic sur une ligne ouvre l'écran concerné.", "Le briefing du matin s'écoute et se lit ici."], mots: [VRAM, AEGIS],
  },
  quotidien: {
    titre: "Quotidien", sert: "La semaine du foyer : agenda, dîners et courses. Ce que tu dis à Hermes apparaît ici, et l'inverse.",
    gestes: ["Écris un dîner directement dans le jour : il s'enregistre quand tu quittes le champ.", "« Remplir les cases vides » choisit les repas qui manquent. « Annuler » défait le dernier changement.", "« Cuisiner ces restes » donne trois recettes avec ce que tu as."],
    mots: [["Prix relevés", "Les prix vus chez l'enseigne choisie. Un article jamais relevé reste sans prix."]],
  },
  conversation: {
    titre: "Conversation", sert: "Parler à Hermes par écrit. Il répond, cherche, lit des fichiers et agit dans tes projets.",
    gestes: ["Tape « / » pour voir les commandes, « @ » pour joindre un fichier.", "Tu peux écrire la suite pendant qu'il répond : elle attend son tour.", "Le panneau de droite dit quel modèle répond et pourquoi."], mots: [CONTEXTE, JETON, AEGIS],
  },
  voice: { titre: "Voix", sert: "Régler ce que Hermes entend et la voix avec laquelle il parle.", gestes: ["Choisis le micro, puis fais un essai court.", "Écoute une voix avant de la garder : son nom ne dit rien de son timbre."] },
  factory: {
    titre: "Atelier", sert: "Décris ce que tu veux construire ; la Factory l'écrit, le teste et te montre le résultat avant de livrer.",
    gestes: ["« Nouveau travail » : une phrase suffit. « Préparer pour la Factory » la précise et te pose les questions utiles.", "« T'attend » : ce qui est bloqué ou prêt, avec la raison.", "« Résultats » : essaie, compare, puis fusionne ou refuse."],
    mots: [["Fusionner", "Copier le résultat dans ton projet. Avant cela, rien n'y a changé."], ["Vérifié sur le disque", "Les fichiers ont été relus après coup, on ne croit pas le modèle sur parole."]],
  },
  models: {
    titre: "Arsenal", sert: "Les modèles installés, le rôle que chacun tient, et les mesures qui ont servi à choisir.",
    gestes: ["« Modèles » : clique sur un nuage pour voir ses forces, sa vitesse et à quoi il sert.", "« Rôles » : qui fait quoi, et le modèle conseillé. Rien ne change sans toi.", "« Lancer les bancs cette nuit » : mesure pendant que tu dors ce qui ne l'est pas encore."], mots: [VRAM, CONTEXTE, JETON, ["Rôle", "Un type de travail : écrire du code, relire, décrire une image."]],
  },
  neural: {
    titre: "Mémoire", sert: "Ce que Hermes retient de toi, de tes projets et de tes documents.",
    gestes: ["« À décider » : garde ou écarte les souvenirs par groupe.", "« Ce qu'il sait » répond à partir de tes documents et cite ses sources.", "Clique une étoile de la galaxie pour lire le souvenir et d'où il vient."],
    mots: [["Quarantaine", "Un souvenir écrit par l'agent, que tu n'as pas encore validé. Il ne sert à rien tant qu'il y est."], ["Embedding", "Une façon de ranger les textes par sens, pour retrouver une idée sans ses mots exacts."]],
  },
  studio: {
    titre: "Studio", sert: "Fabriquer un film : images, plans vidéo, voix, montage. Une ligne par plan, de la fiche au clip.",
    gestes: ["Ouvre un projet, puis avance plan par plan.", "Compare deux essais et note celui que tu gardes.", "La file de nuit rend pendant que tu dors et te prévient à la fin."],
    mots: [["Image clé", "L'image de départ d'un plan, avant que l'action commence."], ["Graine", "Le numéro qui permet de refaire exactement le même rendu."], ["LoRA", "Un petit réglage ajouté à un modèle pour un style ou un personnage."]],
  },
  garde: {
    titre: "Garde", sert: "Ce que l'agent a le droit de faire, ce qui attend ton accord, et l'état des services.",
    gestes: ["Lis les demandes en attente : elles disent quoi, où et pourquoi.", "« Autonomie » règle ce qui passe sans te demander.", "« Services » relance ce qui s'est arrêté."], mots: [AEGIS, ["Service", "Un programme qui tourne en permanence derrière l'application."]],
  },
  reglages: { titre: "Réglages", sert: "Les préférences de l'application, réunies au même endroit.", gestes: ["Cherche un réglage par son nom.", "Un changement s'applique tout de suite."] },
};

/** Un onglet interne (tiroir de la Garde, nœud d'un canevas) prend l'aide de son lieu. */
export function aideDe(vue: string): AideEcran {
  return PAR_ECRAN[vue] ?? PAR_ECRAN[navGroupForView(vue)?.defaultView ?? "dashboard"] ?? PAR_ECRAN.dashboard;
}
