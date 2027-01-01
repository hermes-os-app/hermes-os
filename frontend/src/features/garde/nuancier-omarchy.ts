/** Les échantillons du nuancier Omarchy : la palette de chaque thème installé
 *  (`/usr/share/omarchy/themes/<thème>/colors.toml`, relevée le 2026-10-23).
 *
 *  Ce sont des DONNÉES — l'aperçu d'un thème qui n'est pas actif — et non
 *  l'habillage de l'interface, qui suit toujours le thème actif par les
 *  variables `--hermes-*`. Un thème installé absent de cette table reste
 *  sélectionnable : son échantillon s'affiche « palette non relevée », jamais
 *  une palette inventée. */
export interface Echantillon {
  fond: string; texte: string; accent: string; rouge: string; vert: string; jaune: string;
}

const T = (fond: string, texte: string, accent: string, rouge: string, vert: string, jaune: string): Echantillon =>
  ({ fond, texte, accent, rouge, vert, jaune });

export const NUANCIER: Readonly<Record<string, Echantillon>> = {
  "Catppuccin": T("#1e1e2e", "#cdd6f4", "#89b4fa", "#f38ba8", "#a6e3a1", "#f9e2af"),
  "Catppuccin Latte": T("#eff1f5", "#4c4f69", "#1e66f5", "#d20f39", "#40a02b", "#df8e1d"),
  "Ethereal": T("#060b1e", "#ffcead", "#7d82d9", "#ed5b5a", "#92a593", "#e9bb4f"),
  "Everforest": T("#2d353b", "#d3c6aa", "#7fbbb3", "#e67e80", "#a7c080", "#dbbc7f"),
  "Flexoki Light": T("#fffcf0", "#100f0f", "#205ea6", "#af3029", "#66800b", "#ad8301"),
  "Gruvbox": T("#282828", "#d4be98", "#7daea3", "#ea6962", "#a9b665", "#d8a657"),
  "Hackerman": T("#0b0c16", "#ddf7ff", "#82fb9c", "#50f872", "#4fe88f", "#50f7d4"),
  "Kanagawa": T("#1f1f28", "#dcd7ba", "#7e9cd8", "#c34043", "#76946a", "#c0a36e"),
  "Last Horizon": T("#0f1419", "#c5c8c6", "#8fa1b3", "#cc6666", "#b5bd68", "#f0c674"),
  "Lumon": T("#0d1a1f", "#d8e6e8", "#6fb3c0", "#c75d5d", "#7fa88a", "#d9b96a"),
  "Lupine": T("#1b1626", "#e6dcf0", "#a98ee8", "#e06c8a", "#8fbf8f", "#e0b86a"),
  "Matte Black": T("#121212", "#bebebe", "#e68e0d", "#d35f5f", "#ffc107", "#b91c1c"),
  "Miasma": T("#222222", "#c2c2b0", "#78824b", "#685742", "#5f875f", "#b36d43"),
  "Nord": T("#2e3440", "#d8dee9", "#88c0d0", "#bf616a", "#a3be8c", "#ebcb8b"),
  "Osaka Jade": T("#111c18", "#d6d5bc", "#509475", "#ff5345", "#63b07a", "#e5c736"),
  "Retro 82": T("#0c0a14", "#f0e6d2", "#ff6ec7", "#ff4f4f", "#4fffb0", "#ffd84f"),
  "Ristretto": T("#2c2525", "#e6d9db", "#f38d70", "#fd6883", "#adda78", "#f9cc6c"),
  "Rose Pine": T("#faf4ed", "#575279", "#56949f", "#b4637a", "#286983", "#ea9d34"),
  "Solitude": T("#16181d", "#cfd2d6", "#9aa5b1", "#c4746e", "#8fa58c", "#c9a86a"),
  "Tokyo Night": T("#1a1b26", "#c0caf5", "#7aa2f7", "#f7768e", "#9ece6a", "#ff9e64"),
  "Vantablack": T("#000000", "#e0e0e0", "#8d8d8d", "#ffffff", "#c0c0c0", "#5a5a5a"),
  "White": T("#ffffff", "#000000", "#6e6e6e", "#2b2b2b", "#444444", "#999999"),
};

/** Les noms servis par Omarchy sont en casse d'affichage (« Matte Black ») ; on
 *  tolère aussi les slugs (« matte-black »). */
export function echantillonDe(nom: string): Echantillon | null {
  if (NUANCIER[nom]) return NUANCIER[nom];
  const cle = nom.toLowerCase().replace(/[-_]/g, " ");
  const trouve = Object.keys(NUANCIER).find((k) => k.toLowerCase() === cle);
  return trouve ? NUANCIER[trouve] : null;
}
