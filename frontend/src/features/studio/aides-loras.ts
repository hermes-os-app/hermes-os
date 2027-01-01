// À quoi sert chaque LoRA (demande de l'opérateur, 2026-12-19 : « je ne les retiens pas toutes »). Le nom du fichier ne
// le dit pas ; la fiche de recherche (chaine-labo/recherche/outils-civitai-2026-12.md) reste la source, ceci en est le
// résumé à l'écran. Premier motif trouvé dans le nom du fichier (minuscules) gagne : le plus précis d'abord.

export interface AideLora {
  aide: string;
  /** Force proposée à l'ajout. */
  force?: number;
}

const AIDES: Array<[string, AideLora]> = [
  // Vidéo H3 : déjà cuites dans Singularity V3 combat, ne pas les rajouter.
  ["dasiwa", { aide: "Combats dynamiques. Déjà cuite dans le modèle combat : ne pas l'ajouter." }],
  ["h3_combat_v3", { aide: "Gestes de combat. Déjà cuite dans le modèle combat : ne pas l'ajouter." }],
  ["h3_combat_v2", { aide: "Ancienne version de Combat V3, en doublon avec le modèle combat.", force: 0.8 }],
  ["impact_flow", { aide: "Coups lourds, chocs, recul. Déjà cuite dans le modèle combat : ne pas l'ajouter." }],
  ["motion_repair", { aide: "Répare les membres déformés en mouvement. Déjà cuite : ne pas l'ajouter." }],
  ["shunpo", { aide: "Sakuga, déplacements éclair. Déjà cuite : ne pas l'ajouter." }],
  ["sakuga_staging", { aide: "Mise en scène sakuga. Déjà cuite : ne pas l'ajouter." }],
  ["turbo_fusion", { aide: "Turbo 4 pas. Déjà cuite : ne pas l'ajouter." }],
  // Vidéo H3 : curseurs KinetiX (forces conseillées par l'auteur, aucune testée chez nous).
  ["hit_stop", { aide: "Arrêt net d'une fraction de seconde à l'impact (coup qui porte). +1,5 à +3.", force: 2 }],
  ["windup", { aide: "Préparation ralentie avant le coup (anticipation). +1,5 à +2.", force: 1.5 }],
  ["weapon_speed", { aide: "Vitesse de la lame ou de l'arme. +1,3 à +1,6.", force: 1.3 }],
  ["surface_friction", { aide: "Pieds qui glissent et freinent au sol (dérapage, réception). +2,5.", force: 2.5 }],
  ["wing_flap", { aide: "Fréquence des battements d'ailes. Négatif = lents et lourds (dragon).", force: -2 }],
  ["fire_explosion", { aide: "Force d'une explosion ou d'un souffle de feu. +2.", force: 2 }],
  ["impact_strobe", { aide: "Éclair blanc d'une ou deux images à l'impact. +1.", force: 1 }],
  ["time_accelerator", { aide: "Accélère toute la scène (horloge globale). +1.", force: 1 }],
  ["action_speed", { aide: "Vitesse des gestes : négatif = ralenti ample, positif = rapide. −4 à +4.", force: 3 }],
  ["motion_speed", { aide: "Vitesse globale du mouvement, −8 à +8.", force: 4 }],
  ["bullettime", { aide: "Action, arrêt, ralenti, puis retour à la vitesse (instant suspendu).", force: 0.8 }],
  // Vidéo H3 : styles.
  ["frieren_h3img", { aide: "H3 Image : style Frieren (effet discret).", force: 0.8 }],
  ["frieren", { aide: "Style anime Frieren (doux, lumineux)." , force: 0.7 }],
  ["jjk_h3", { aide: "Style Jujutsu Kaisen (MAPPA), combats nerveux. Mot : « 2d anime style, Jujutsu Kaisen style ».", force: 0.7 }],
  ["ta86_inkriot", { aide: "Encre nerveuse (mythologie, xianxia). Mot : « ta86_inkriot ». Licence : essai seulement.", force: 0.7 }],
  ["yourname", { aide: "Style Shinkai (Your Name) : ciels, lumière, décors.", force: 0.7 }],
  ["late-1990s", { aide: "Anime de cinéma des années 1990.", force: 0.7 }],
  ["anime_slider", { aide: "Pousse le rendu vers l'anime (curseur).", force: 1 }],
  ["bouncev", { aide: "Mouvement de poitrine (non vérifié en anime).", force: 0.8 }],
  ["nafasp", { aide: "Anatomie et mouvement du corps (déjà dans l'ancien cuit fusion4).", force: 0.7 }],
  // H3 Image.
  ["fidelity", { aide: "H3 Image : garde mieux les références (déjà cuite dans fid_det_hair).", force: 1 }],
  ["superdetail", { aide: "H3 Image : plus de détail fin (déjà cuite dans fid_det_hair).", force: 0.55 }],
  ["ha8ir", { aide: "H3 Image : cheveux plus nets (déjà cuite). Mot : « ha8ir ».", force: 0.8 }],
  ["sh4rpd3tails", { aide: "H3 Image : netteté des mèches et des plis (réglage validé, 0,7). Mot : « Sh4rpD3tails ».", force: 0.7 }],
  ["darkestghibli", { aide: "H3 Image : conte sombre façon Ghibli. Mot : « Studio Ghibli Dark Fairytale ».", force: 0.8 }],
  ["celshaded", { aide: "H3 Image : aplats cel-shading (peut transformer les décors).", force: 0.8 }],
  ["r3alm", { aide: "H3 Image : hachures façon Realmforge (grossit les décors).", force: 0.8 }],
  // Krea 2 (planches, décors, images clés).
  ["identity_edit", { aide: "Krea 2 : retouche en gardant le personnage d'une référence (outil « Retoucher »).", force: 1 }],
  ["depth-control", { aide: "Krea 2 : impose une carte de profondeur (taille et place des éléments).", force: 1 }],
  ["detailer", { aide: "Krea 2 : plus de détail fin.", force: 0.5 }],
  ["pov_slider", { aide: "Krea 2 : vue subjective (à la première personne).", force: 1 }],
  ["camera_back", { aide: "Krea 2 : curseur de caméra, vue de dos.", force: 1 }],
  ["camera_height", { aide: "Krea 2 : curseur de hauteur de caméra (plongée, contre-plongée).", force: 1 }],
  ["camera_orbit", { aide: "Krea 2 : curseur de rotation de caméra autour du sujet.", force: 1 }],
  ["90s_anime_aesthetic", { aide: "Krea 2 : anime des années 90.", force: 0.8 }],
  ["90s_anime_melancholy", { aide: "Krea 2 : anime 90 mélancolique.", force: 0.8 }],
  ["dark_fantasy_90s", { aide: "Krea 2 : dark fantasy anime 90.", force: 0.8 }],
  ["linanime", { aide: "Krea 2 : anime au trait net.", force: 0.8 }],
  ["pencil_sketch", { aide: "Krea 2 : croquis au crayon (storyboard).", force: 0.8 }],
  ["arcane", { aide: "Krea 2 : peinture 2,5D façon Arcane. Mot : « arcanekreastyle ». Licence : essai seulement.", force: 0.8 }],
  ["hocf", { aide: "Krea 2 : empâtement 2,5D (Impasto). Licence : essai seulement.", force: 0.8 }],
  ["shinkai", { aide: "Krea 2 : style Makoto Shinkai (ciels, lumière). Licence : essai seulement.", force: 0.8 }],
  ["ufotable", { aide: "Krea 2 : style Ufotable (combat, effets lumineux). Mot : « @uf0tbl3 ».", force: 0.8 }],
  ["zinkwash", { aide: "Krea 2 : encre sumi-e. Mot : « Zen Ink Wash Sumi-e ».", force: 0.8 }],
  ["yoshiamo", { aide: "Krea 2 : aquarelle façon Amano (Final Fantasy), style retenu.", force: 0.8 }],
];

export function aideLora(fichier: string): AideLora | undefined {
  const nom = (fichier.split("/").pop() ?? fichier).toLowerCase();
  return AIDES.find(([motif]) => nom.includes(motif))?.[1];
}
