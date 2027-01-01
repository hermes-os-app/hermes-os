import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import "./omarchy-theme.css";
import "./operator.css";
import "./braise.css";
import "./telephone.css";
import { Providers } from "@/components/providers";
import { OmarchyThemeBridge } from "@/features/theme/omarchy-theme-bridge";

/* Three type roles, deliberately paired — and, unlike the previous config,
 * actually loaded. The old setup declared JetBrains Mono in tailwind.config
 * without ever loading it, so every `font-mono` reading in the cockpit
 * silently rendered in whatever monospace the OS happened to supply.
 *
 * Chakra Petch — display. Squared terminals and clipped corners: an
 *   instrument face, not a web headline. Used for numerals, screen titles
 *   and the wordmark, where type should feel stamped rather than typed.
 * Barlow — interface. A grotesk drawn from signage and transport lettering;
 *   slightly narrow, so dense operational labelling stays legible.
 * JetBrains Mono — data (Braise, 2026-10-23). Chargée sous l'ancienne variable
 *   `--font-plex` : une vingtaine de règles la nomment, et la renommer
 *   n'apporterait rien à l'écran. Chiffres tabulaires, 0 barré.
*/
/* Dans le dépôt depuis le 2026-12-23 : `next/font/google` les demandait à Google à chaque construction, et un essai
 * d'installation Windows a échoué parce que Google n'avait pas répondu. */
const chakra = localFont({
  src: [
    { path: "./polices/chakra-petch-500.woff2", weight: "500" },
    { path: "./polices/chakra-petch-600.woff2", weight: "600" },
    { path: "./polices/chakra-petch-700.woff2", weight: "700" },
  ],
  variable: "--font-chakra",
  display: "swap",
});

const barlow = localFont({
  src: [
    { path: "./polices/barlow-400.woff2", weight: "400" },
    { path: "./polices/barlow-500.woff2", weight: "500" },
    { path: "./polices/barlow-600.woff2", weight: "600" },
  ],
  variable: "--font-barlow",
  display: "swap",
});

const plex = localFont({
  src: "./polices/jetbrains-mono-400-600.woff2",
  weight: "400 600",
  variable: "--font-plex",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Hermes OS",
  description: "L'assistant privé qui agit, et prouve ce qu'il a fait.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" className={`dark ${chakra.variable} ${barlow.variable} ${plex.variable}`}>
      <body>
        <Providers>
          <OmarchyThemeBridge />
          {children}
        </Providers>
      </body>
    </html>
  );
}
