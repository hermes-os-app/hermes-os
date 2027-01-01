"use client";

/**
 * Notifications légères du Cockpit (lot 10, 2026-10-14).
 *
 * Un observateur du flux d'événements déjà reçu (`liveEvents`, alimenté
 * par `FluxEvenements`) — pas une seconde connexion, pas un second
 * raisonnement : chaque notification traduit un événement que le backend a
 * publié, avec ce qu'il dit, sans rien en déduire. Les mêmes signaux que
 * les notifications push mobiles (`backend/mobile/notifications.py`), plus
 * la stagnation d'une mission.
 *
 * « Vérifiée » ne s'affiche que si le backend a posé `qualite: verifiee` ;
 * une mission terminée sans mesure se dit terminée, pas réussie.
 */
import { useEffect, useRef, useState } from "react";
import { useCockpitStore } from "@/hooks/use-store";
import type { SystemEvent } from "@/types/hermes";

export interface NotificationLegere {
  id: string;
  titre: string;
  corps: string;
  ton: "ok" | "alerte" | "erreur";
}

/** `null` : pas une notification. Exporté pour les tests. */
export function traduire(e: SystemEvent): NotificationLegere | null {
  const p = e.payload ?? {};
  const mission = String(p.mission_id ?? "").slice(0, 12);
  switch (e.type) {
    case "mission.completed": {
      const echecs = Number(p.failed ?? 0);
      const q = String(p.qualite ?? "non_mesuree");
      if (echecs) return { id: e.id, titre: "Mission terminée avec des échecs", corps: `${echecs} tâche(s) en échec · ${mission}`, ton: "erreur" };
      if (q === "verifiee") return { id: e.id, titre: "Mission terminée et vérifiée", corps: mission, ton: "ok" };
      if (q === "contredite") return { id: e.id, titre: "Mission terminée — vérification contredite", corps: mission, ton: "erreur" };
      return { id: e.id, titre: "Mission terminée", corps: `${q === "partielle" ? "vérification partielle" : "non vérifiée"} · ${mission}`, ton: "alerte" };
    }
    case "mission.unverified":
      return { id: e.id, titre: "Mission non vérifiée", corps: `réussite annoncée, rien de changé sur le disque · ${mission}`, ton: "erreur" };
    case "mission.stagnation":
      return { id: e.id, titre: "Mission bloquée", corps: String(p.raison ?? p.reason ?? "aucun progrès entre deux tentatives — intervention demandée"), ton: "erreur" };
    case "approval.requested":
    case "validation.request":
      return { id: e.id, titre: "Accord demandé", corps: String(p.action_type ?? p.description ?? "une action attend ton accord"), ton: "alerte" };
    case "maj.composant": {
      // Le résultat d'un composant mis à jour depuis le Cockpit (backend/maj/centre.py).
      const nom = ({ hermes_os: "Hermes OS", hermes_agent: "Hermes Agent", llamacpp: "llama.cpp" } as Record<string, string>)[String(p.composant)] ?? String(p.composant);
      if (p.etat === "reussi") return { id: e.id, titre: `${nom} mis à jour`, corps: String(p.message ?? ""), ton: "ok" };
      if (p.etat === "echoue") return { id: e.id, titre: `Mise à jour de ${nom} en échec`, corps: String(p.message ?? ""), ton: "erreur" };
      return null;
    }
    case "execution.failed":
      return { id: e.id, titre: "Une tâche a échoué", corps: String(p.reason ?? p.error ?? "voir la mission"), ton: "erreur" };
    case "chat.reponse.prete":
      // Sur l'écran même de la conversation, elle se lit déjà : l'avis sert ailleurs, ou fenêtre cachée.
      return { id: e.id, titre: p.statut === "erreur" ? "La réponse s'est arrêtée" : "Réponse prête",
        corps: `après ${Math.max(1, Math.round(Number(p.duree_s ?? 60) / 60))} min de travail`, ton: p.statut === "erreur" ? "erreur" : "ok" };
    case "chat.travail.fini": {
      const noms: Record<string, string> = { fond: "Travail de fond fini", objectif: "Objectif atteint", repete: "Demande répétée", surveille: "C'est arrivé", relecture: "Relecture finie" };
      const fini = p.statut === "fini";
      return { id: e.id, titre: fini ? noms[String(p.genre)] ?? "Travail fini" : "Un travail du chat s'est arrêté",
        corps: [p.titre, p.detail].filter(Boolean).map(String).join(" · ").slice(0, 200), ton: fini ? "ok" : "erreur" };
    }
    case "amelioration.finie":
      return { id: e.id, titre: p.etat === "installee" ? "Amélioration installée" : p.etat === "annulee" ? "Amélioration retirée" : "Amélioration non installée",
        corps: String(p.raison || p.titre || ""), ton: p.etat === "refusee" ? "erreur" : "ok" };
    default:
      return null;
  }
}

const DUREE_MS = 9000;

export function NotificationsLegeres() {
  const evenements = useCockpitStore((s) => s.liveEvents);
  const [visibles, setVisibles] = useState<NotificationLegere[]>([]);
  const vus = useRef<Set<string>>(new Set());
  const premier = useRef(true);

  useEffect(() => {
    // Au montage, le flux déjà reçu est de l'histoire : on ne le rejoue pas.
    if (premier.current) {
      premier.current = false;
      for (const e of evenements) vus.current.add(e.id);
      return;
    }
    const neuves: NotificationLegere[] = [];
    for (const e of evenements) {
      if (vus.current.has(e.id)) continue;
      vus.current.add(e.id);
      const n = traduire(e);
      if (n) neuves.push(n);
    }
    if (!neuves.length) return;
    setVisibles((v) => [...neuves, ...v].slice(0, 3));
    // L'onglet caché : la notification du système, seulement si
    // l'opérateur l'a déjà permise — jamais de demande de permission ici.
    if (typeof document !== "undefined" && document.hidden && typeof Notification !== "undefined"
      && Notification.permission === "granted") {
      for (const n of neuves) new Notification(`Hermes — ${n.titre}`, { body: n.corps, tag: n.id });
    }
    const t = window.setTimeout(() => setVisibles((v) => v.filter((x) => !neuves.includes(x))), DUREE_MS);
    return () => window.clearTimeout(t);
  }, [evenements]);

  // Sur un téléphone, en bas, la pile couvrait le bouton « Rendre » du Studio (2026-12-11) : elle passe en haut.
  return (
    <div className="pointer-events-none fixed inset-x-3 top-3 z-50 flex flex-col gap-2 sm:inset-x-auto sm:bottom-10 sm:right-4 sm:top-auto sm:w-80" aria-live="polite">
      {visibles.map((n) => (
        <div key={n.id} role="status"
          className={`pointer-events-auto rounded-lg border bg-hermes-card/95 px-3 py-2 shadow-xl backdrop-blur ${
            n.ton === "ok" ? "border-hermes-green/40" : n.ton === "erreur" ? "border-hermes-red/40" : "border-hermes-amber/40"}`}>
          <div className="flex items-start gap-2">
            <span className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
              n.ton === "ok" ? "bg-hermes-green" : n.ton === "erreur" ? "bg-hermes-red" : "bg-hermes-amber"}`} />
            <div className="min-w-0 flex-1">
              <div className="text-petit font-medium text-hermes-text-bright">{n.titre}</div>
              {n.corps && <div className="truncate text-petit text-hermes-muted">{n.corps}</div>}
            </div>
            <button onClick={() => setVisibles((v) => v.filter((x) => x.id !== n.id))}
              aria-label="Fermer" className="text-petit text-hermes-dim hover:text-hermes-text">✕</button>
          </div>
        </div>
      ))}
    </div>
  );
}
