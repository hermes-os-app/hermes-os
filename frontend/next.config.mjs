// En JavaScript et non en TypeScript : le paquet livre node_modules sans TypeScript, et `next start` l'installait alors chez l'utilisateur,
// avec 300 autres paquets. Sans réseau à ce moment-là, le cockpit ne s'ouvrait pas (2027-01-01).
/** @typedef {import("next").NextConfig} NextConfig */

// Un worktree essaie son écran contre son propre serveur (`.claude/preview-worktree.sh <port> <serveur>`) ; partout ailleurs, 8000.
const SERVEUR = process.env.HERMES_SERVEUR_ESSAI || "http://127.0.0.1:8000";

/** @type {NextConfig} */
const nextConfig = {
  // Le service frontend tourne en `next dev` : son pastillon « N » se posait sur
  // le bouton « Aller à… » de la barre du haut (refonte Braise, 2026-10-23).
  devIndicators: false,
  // Aucun écran n'utilise `next/image`, mais `/_next/image` répondait quand même : c'est par là que passait l'exécution de code
  // sans authentification corrigée en 15.5.28 (GHSA-2464-fhr4-w9xw). Fermé, une prochaine faille du même genre ne nous touche pas.
  images: { unoptimized: true },
  transpilePackages: ["lucide-react"],

  // Sans cela, Next redirige `/comfy/` vers `/comfy` (308), et les
  // chemins RELATIFS du HTML de ComfyUI — `assets/...`, `user.css` — se
  // resolvent alors contre `/` au lieu de `/comfy/`. La page se charge,
  // aucune de ses ressources ne suit.
  skipTrailingSlashRedirect: true,

  // ComfyUI servi sous notre propre origine (HOS-194).
  //
  // Sans cela, l'iframe du Studio Center recevait **403** : ComfyUI
  // installe `origin_only_middleware` (server.py:239) qui refuse toute
  // requete dont l'en-tete `Origin` ne correspond pas au sien, et
  // localhost:3010 n'est pas 127.0.0.1:8188.
  //
  // La reecriture est faite **cote serveur** : la requete part de Next,
  // sans en-tete `Origin`, et passe donc le garde — qu'on laisse ainsi
  // intact. L'alternative, `--enable-cors-header`, aurait supprime ce
  // garde pour tout le monde : verifie, une origine quelconque obtenait
  // alors 200. On prefere ne rien desarmer.
  async rewrites() {
    return [
      { source: "/comfy", destination: "http://127.0.0.1:8188/" },
      { source: "/comfy/:chemin*", destination: "http://127.0.0.1:8188/:chemin*" },
      // Pose Studio (public/pose-studio.html) appelle la bibliothèque de poses de son nœud par des chemins absolus.
      { source: "/vnccs/:chemin*", destination: "http://127.0.0.1:8188/vnccs/:chemin*" },
      { source: "/api/v1/:path*", destination: `${SERVEUR}/api/v1/:path*` },
      // L'application de Jarvis, fichiers sans secret servis par la porte mobile : le fond du chat
      // et le mode Jarvis du PC la chargent telle quelle, sans seconde version à entretenir.
      { source: "/mobile/:path*", destination: "http://127.0.0.1:8020/mobile/:path*" },
      // Le flux d'événements temps réel (lib/events.ts, hooks/use-websocket.ts)
      // se connecte à la même origine depuis le 2026-09-30. Sans cette
      // réécriture, Next acceptait l'upgrade sur `/ws` sans rien derrière :
      // socket ouverte, zéro trame, et la barre d'état affichait « Temps
      // réel coupé » en permanence. Next proxifie les upgrades WebSocket des
      // réécritures externes (router-server.js, `upgradeHandler`).
      { source: "/ws", destination: `${SERVEUR}/ws` },
      // Les sockets de Jarvis sur le PC : par `/api/v1`, couvert par le middleware, la poignée de main
      // portant le jeton d'appareil en sous-protocole ferme en 1006 ; par ce chemin elle s'ouvre (2026-11-05).
      { source: "/jarvis-ws/:path*", destination: `${SERVEUR}/api/v1/:path*` },
    ];
  },

  experimental: {
    // Le proxy des réécritures coupe à 30 s par défaut et rend alors un
    // 500, alors que le backend continue : mesuré le 2026-09-30, un
    // `POST /missions` (décomposition par l'orchestrateur, llama-server
    // rechargé) a pris 67 s — la mission existait, le Cockpit affichait un
    // échec. `/missions/{id}/start` et `/autonomous/start` attendent la fin
    // de l'exécution, soit des minutes. Ce délai est une inactivité de
    // socket : il ne coupe jamais un flux qui émet.
    proxyTimeout: 30 * 60 * 1000,
    // `/api/v1` passe par le middleware (jeton), et Next y tronque tout corps au-delà de 10 Mio sans erreur : l'envoi
    // d'une référence de 10,5 Mo restait « Envoi… » sans fin dans le Studio (2026-12-12). Plafond aligné sur celui du
    // backend pour les médias (`TELEVERSEMENT_MEDIA_MAX_OCTETS`, 300 Mo).
    middlewareClientMaxBodySize: "300mb",
  },
};

export default nextConfig;
