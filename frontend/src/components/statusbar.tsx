"use client";

import { useEffect, useState } from "react";
import { useCockpitOverview, useLoadedModels, useSystemHealth } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { useTravauxModeles } from "@/hooks/use-travaux-modeles";
import { traduire } from "@/components/notifications-legeres";
import { libelleCouverture, recenserSante } from "@/lib/cockpit/etats";
import { nomModele, pluriel } from "@/lib/noms";

/** Le pied de page répond à trois questions : est-ce que tout marche, qu'est-ce qui est chargé, qu'est-ce qui
 *  tourne.
 *
 *  2026-12-23 : il portait « Harnais jetable », « Runtimes 1/9 », « Agents 0/14 » et le nom interne du dernier
 *  événement. Vrai, et illisible pour qui n'a pas écrit le code. Ces compteurs vivent dans Garde › Services.
 *  Des tirets tant que les données ne sont pas arrivées, jamais un retour à `null` qui ferait sauter la page. */
export function StatusBar() {
  const { data: situation } = useCockpitOverview();
  const { data: sante } = useSystemHealth();
  const { data: charges } = useLoadedModels();
  const { liveEvents, wsConnected, setActiveView } = useCockpitStore();
  const occupe = useTravauxModeles().find((t) => t.etat === "calcule" || t.etat === "attend");

  const couverture = recenserSante(sante?.subsystems);
  const statut = sante?.status ?? "UNKNOWN";
  // Une connexion jamais établie n'est pas perdue : à l'ouverture le serveur met une demi-minute à répondre, et la
  // première phrase d'une installation neuve était une alarme (essai Windows du 2027-01-01). Passé une minute, c'en est une.
  const [patience, setPatience] = useState(true);
  useEffect(() => { const t = setTimeout(() => setPatience(false), 60_000); return () => clearTimeout(t); }, []);
  const demarre = !wsConnected && !sante && patience;
  const etat = demarre ? "Hermes OS démarre…"
    : !wsConnected ? "Connexion au serveur perdue"
    : statut === "HEALTHY" ? "Tout fonctionne"
    : statut === "DEGRADED" ? `${pluriel(couverture?.problemes.length ?? 1, "point à regarder", "points à regarder")}`
    : statut === "UNKNOWN" ? "État en cours de lecture" : "Une panne à traiter";
  const ton = demarre ? "" : !wsConnected || statut === "UNHEALTHY" ? "alarme" : statut === "DEGRADED" ? "chaud" : statut === "HEALTHY" ? "bon" : "";
  const modeles = charges?.models ?? [];
  const actives = situation?.compte?.actives;
  // Le dernier événement qui veut dire quelque chose pour toi, dans les mêmes mots que la notification.
  const dernier = liveEvents.map(traduire).find((n) => n !== null);

  return (
    <footer className="b-pied">
      <button onClick={() => setActiveView("system")} title={couverture ? libelleCouverture(couverture) : undefined}>
        <span className={`b-point ${ton}`} aria-hidden="true" /> <i>{etat}</i>
      </button>
      <button onClick={() => setActiveView("models")} title={modeles.map((m) => m.name).join(", ") || "La carte est libre"}>
        {modeles.length ? <>Chargé : <i>{modeles.map((m) => nomModele(m.name)).join(", ")}</i></> : charges ? "Aucun modèle chargé" : "––"}
      </button>
      <span>{actives === undefined ? "––" : actives ? <i>{pluriel(actives, "travail en cours", "travaux en cours")}</i>
        : occupe ? <i>{occupe.nom} {occupe.etat === "attend" ? "en attente de la carte" : "en cours"}</i> : "Aucun travail en cours"}</span>
      <span className="min-w-0 flex-1 truncate text-right">
        {dernier ? <>{dernier.titre}{dernier.corps ? ` : ${dernier.corps}` : ""}</> : null}
      </span>
    </footer>
  );
}
