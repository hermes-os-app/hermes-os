import type { Config } from "tailwindcss";

/** Colours are declared here AND as CSS variables in globals.css. That
 *  duplication is load-bearing: without the entries below, `text-hermes-muted`
 *  and friends compile to nothing and every label silently inherits the body
 *  colour. Keep the two files in sync.
 *
 *  "SODIUM" redesign: the legacy key names (cyan/magenta/violet/green/amber)
 *  are kept as the public API so all 22 Centers pick up the new palette
 *  without 22 simultaneous edits — but every value now resolves through the
 *  CSS variables, which point at the new industrial palette. The name says
 *  cyan; the colour is sodium amber. New work should prefer the semantic
 *  names (sodium/glacier/steel/arc/gold/alarm). */
/** Couleur à variable CSS qui accepte le modificateur d'opacité.
 *
 *  2026-09-27 : déclarées en `"var(--hermes-x)"` nu, les couleurs ne
 *  supportaient pas `/70` — Tailwind 3 ne sait pas y injecter une
 *  opacité et **ne générait pas la classe**. Des centaines de
 *  `border-hermes-border/70`, `bg-hermes-sodium/10`… n'existaient donc pas :
 *  les bordures prenaient la couleur du texte (cadres blancs) et les fonds
 *  teintés restaient vides. Sous cette forme, l'opacité passe par
 *  `color-mix`, qui accepte aussi une variable elle-même en `color-mix`
 *  (palette Omarchy dérivée). */
function v(nom: string): string {
  return `color-mix(in srgb, var(--hermes-${nom}) calc(<alpha-value> * 100%), transparent)`;
}

export default {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        hermes: {
          // Chassis — cold carbon
          bg: v("bg"),
          "bg-deep": v("bg-deep"),
          surface: v("surface"),
          card: v("card"),
          elevated: v("elevated"),
          border: v("border"),
          "border-bright": v("border-bright"),

          // Signal — semantic names, preferred for new work
          sodium: v("sodium"),
          "sodium-deep": v("sodium-deep"),
          glacier: v("glacier"),
          steel: v("steel"),
          arc: v("arc"),
          gold: v("gold"),
          alarm: v("alarm"),

          // Legacy aliases — same values, old names, so existing markup works
          cyan: v("cyan"),
          "cyan-dim": v("cyan-dim"),
          magenta: v("magenta"),
          violet: v("violet"),
          green: v("green"),
          amber: v("amber"),
          red: v("red"),
          blue: v("blue"),
          "amber-bright": v("amber-bright"),
          purple: v("purple"),

          // Type
          text: v("text"),
          "text-bright": v("text-bright"),
          muted: v("muted"),
          dim: v("dim"),
        },
      },
      /** L'échelle de texte (2026-12-23) : un millier de textes faisaient 8 à 11,5 px, illisibles à un mètre de l'écran.
       *  En `rem` : le réglage « Taille du texte » agrandit tout en changeant la seule taille de `html`. */
      fontSize: {
        mini: "0.75rem",      // 12 px, une étiquette
        petit: "0.8125rem",   // 13 px, un détail
        corps: "0.875rem",    // 14 px, le texte courant
        lu: "0.9375rem",      // 15 px, ce qui se lit vraiment
        titre: "1.25rem",     // 20 px, le titre d'un écran
      },
      fontFamily: {
        // Three roles, actually loaded via next/font in app/layout.tsx.
        // The previous config declared JetBrains Mono and never loaded it,
        // so every `font-mono` label silently fell back to the OS default.
        display: ["var(--font-chakra)", "var(--font-barlow)", "system-ui", "sans-serif"],
        sans: ["var(--font-barlow)", "system-ui", "sans-serif"],
        mono: ["var(--font-plex)", "ui-monospace", "monospace"],
      },
      boxShadow: {
        "glow-cyan": "var(--glow-sodium)",
        "glow-sodium": "var(--glow-sodium)",
        "glow-magenta": "var(--glow-glacier)",
        "glow-green": "var(--glow-arc)",
        "glow-red": "var(--glow-alarm)",
        "glow-amber": "var(--glow-gold)",
        panel: "var(--shadow-panel)",
      },
      animation: {
        "pulse-slow": "pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        "fade-in": "fadeIn 0.45s ease-out",
        "slide-up": "slideUp 0.4s cubic-bezier(0.16, 1, 0.3, 1)",
        "count-in": "count-in 0.5s cubic-bezier(0.16, 1, 0.3, 1) backwards",
        "glow-breathe": "glow-breathe 3.4s ease-in-out infinite",
        shimmer: "shimmer 0.7s ease-out",
      },
      keyframes: {
        fadeIn: { "0%": { opacity: "0" }, "100%": { opacity: "1" } },
        slideUp: {
          "0%": { opacity: "0", transform: "translateY(10px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
      },
      transitionTimingFunction: {
        // Decelerating ease for anything that "arrives" on screen.
        "out-expo": "cubic-bezier(0.16, 1, 0.3, 1)",
        // Slight overshoot, for controls that should feel sprung.
        "out-back": "cubic-bezier(0.34, 1.56, 0.64, 1)",
      },
    },
  },
  plugins: [],
} satisfies Config;
