// Hermes Mobile — service worker. Il garde la coquille (HTML, CSS, JS)
// pour qu'une reprise hors réseau affiche « hors ligne » plutôt qu'une page
// d'erreur du navigateur. Il ne met JAMAIS l'API en cache : un état de
// Hermes servi d'un cache serait un état faux présenté comme vrai.
const CACHE = "hermes-mobile-v45";
const COQUILLE = ["/mobile/", "/mobile/index.html", "/mobile/styles.css", "/mobile/js/app.js",
  "/mobile/js/noyau.js", "/mobile/js/noms.js", "/mobile/js/langue.js", "/mobile/js/anglais.js", "/mobile/js/vue-accords.js", "/mobile/js/vue-acces.js", "/mobile/js/couronne.js", "/mobile/js/vue-foyer.js", "/mobile/js/vue-essais.js", "/mobile/js/jarvis.js", "/mobile/js/rendu.js", "/mobile/js/theme.js",
  "/mobile/js/figure.js", "/mobile/js/nuee.js", "/mobile/js/orbe-allures.js", "/mobile/js/omarchy-palette.js",
  "/mobile/polices/chakra-petch-600.woff2", "/mobile/polices/barlow-400.woff2",
  "/mobile/polices/barlow-500.woff2", "/mobile/polices/barlow-600.woff2",
  "/mobile/polices/plex-mono-500.woff2", "/mobile/js/vue-jarvis.js", "/mobile/js/direct.js", "/mobile/js/micro-worklet.js",
  "/mobile/js/notifications.js", "/mobile/js/version.js", "/mobile/js/hors-ligne.js",
  "/mobile/manifest.webmanifest", "/mobile/icone-192.png", "/mobile/badge.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(COQUILLE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((cles) => Promise.all(cles.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// Accord demandé, mission terminée, tâche en échec (backend/mobile/
// notifications.py) : un JSON {titre, corps, vue} chiffré pour ce seul
// navigateur, jamais lu par le service du fournisseur (FCM…).
self.addEventListener("push", (e) => {
  let p = { titre: "Hermes", corps: "" };
  try {
    if (e.data) p = { ...p, ...e.data.json() };
  } catch { /* charge illisible : le titre par défaut suffit */ }
  e.waitUntil(Promise.all([
    self.registration.showNotification(p.titre, {
      body: p.corps, icon: "/mobile/icone-192.png", badge: "/mobile/badge.png",
      // Même étiquette = la dernière remplace la précédente ; sans `renotify`, elle le ferait sans sonner (une file de rendus).
      tag: p.vue || "hermes", renotify: true, data: { vue: p.vue || "", cle: p.cle || "" },
      // Absente pour une action grave : elle se décide dans l'application, où l'on voit ce qu'elle fait.
      ...(p.cle ? { requireInteraction: true, actions: [{ action: "accorder", title: "Accorder" }, { action: "refuser", title: "Refuser" }] } : {}),
    }),
    // La pastille sur l'icône (Badging API) : un drapeau générique, pas un
    // compte exact — compter juste exigerait un stockage persistant ici
    // (une PWA en arrière-plan n'a pas `localStorage`) pour une information
    // que l'app efface de toute façon dès qu'on l'ouvre.
    self.navigator?.setAppBadge?.().catch(() => {}),
  ]));
});

// La clé vaut une fois, pour cette demande et ce téléphone (`backend/mobile/accord_direct.py`). Le résultat se dit toujours :
// une notification qui disparaît sans un mot laisse croire que c'est fait.
async function decider(cle, accorder) {
  let corps = accorder ? "Accordé." : "Refusé.";
  try {
    const r = await fetch("/api/v1/mobile/notification/decision", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cle, accorder }) });
    if (!r.ok) corps = (await r.json().catch(() => ({}))).detail || "La décision n'est pas passée.";
  } catch { corps = "Ton PC n'a pas répondu : rien n'a été décidé."; }
  await self.registration.showNotification("Hermes", { body: corps, icon: "/mobile/icone-192.png", badge: "/mobile/badge.png", tag: "accords", data: { vue: "accords" } });
}

// Un clic ouvre l'onglet déjà ouvert sur le bon écran, plutôt que d'en
// empiler un second : un téléphone n'a pas de place pour ça.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  self.navigator?.clearAppBadge?.().catch(() => {});
  const { vue = "", cle = "" } = e.notification.data || {};
  if (cle && (e.action === "accorder" || e.action === "refuser")) {
    e.waitUntil(decider(cle, e.action === "accorder"));
    return;
  }
  e.waitUntil((async () => {
    const liste = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const cible = liste.find((c) => c.url.includes("/mobile/"));
    if (cible) {
      cible.postMessage({ type: "hermes.notification", vue });
      await cible.focus();
    } else {
      await self.clients.openWindow(`/mobile/${vue ? `#vue=${vue}` : ""}`);
    }
  })());
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || !url.pathname.startsWith("/mobile/")) return;
  // Réseau d'abord : le client suit le dépôt. Le cache ne sert qu'hors ligne.
  e.respondWith(fetch(e.request).then((r) => {
    const copie = r.clone();
    if (r.ok) caches.open(CACHE).then((c) => c.put(e.request, copie));
    return r;
  }).catch(() => caches.match(e.request).then((r) => r || caches.match("/mobile/index.html"))));
});
