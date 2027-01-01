"use client";

/** Le côté technique, replié : ce que Hermes OS déclare sans l'exécuter, et les routes que son serveur expose réellement. */
import { useQuery } from "@tanstack/react-query";
import { Repli } from "@/features/atelier/pieces";
import { useTools, useToolsHealth } from "@/hooks/use-api";
import { useBackendCapabilities } from "@/hooks/use-omarchy";
import { pluriel } from "@/lib/noms";
import { skillsClient } from "@/services/client";
import { nomOutil } from "./capacites-logique";
import { Grille, Volet } from "./capacites-pieces";

export function CoteTechnique({ correlation }: { correlation?: string }) {
  return (
    <div>
      <RegistreDeclare />
      <Distributeur />
      <ContratHttp />
      <p className="max-w-prose pt-3 text-petit text-hermes-muted">Cet inventaire ne porte aucun Run : {correlation || "le lien avec les missions n'est pas mesuré"}.</p>
    </div>
  );
}

function RegistreDeclare() {
  const tools = useTools();
  const sante = useToolsHealth();
  const liste = Array.isArray(tools.data) ? tools.data : [];
  return (
    <Repli titre="Outils déclarés, que rien n'exécute ici" note={tools.isLoading ? "lecture…" : tools.isError ? "illisible" : pluriel(liste.length, "outil")}>
      <Volet requete={tools} vide={liste.length ? null : "Aucun outil déclaré."}>
        <p className="mb-2 max-w-prose text-petit text-hermes-muted">
          Santé : {sante.data && sante.data.total > 0 ? `${sante.data.healthy} sur ${sante.data.total} en état, ${sante.data.avg_latency_ms.toFixed(0)} ms en moyenne.` : "non mesurée, aucun n'a été essayé."}
        </p>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-corps text-hermes-text">
          {liste.map((t) => <li key={t.id} title={`${t.name} · ${t.description}`}>{nomOutil(t.name)}</li>)}
        </ul>
      </Volet>
    </Repli>
  );
}

/** Le registre que Hermes OS distribuerait lui-même : distinct de ce que l'agent porte déjà, et jamais peuplé à ce jour. */
function Distributeur() {
  return <Repli titre="Compétences que Hermes OS distribuerait lui-même"><ListeDistributeur /></Repli>;
}
function ListeDistributeur() {
  const q = useQuery({ queryKey: ["skills", "distributeur"], queryFn: () => skillsClient.list(), staleTime: 60_000 });
  const n = q.data?.length ?? 0;
  return (
    <Volet requete={q} vide={n ? null : "Aucune. Ce registre n'a jamais été rempli : la liste du haut montre ce qui existe réellement."}>
      <p className="text-corps text-hermes-text">{pluriel(n, "compétence enregistrée", "compétences enregistrées")}.</p>
    </Volet>
  );
}

function ContratHttp() {
  const cap = useBackendCapabilities();
  return (
    <Repli titre="Routes du serveur" note={cap.isPending ? "lecture…" : cap.isError ? "illisible" : pluriel(cap.data?.total ?? 0, "route")}>
      <Routes liste={cap.data?.capabilities ?? []} />
    </Repli>
  );
}

function Routes({ liste }: { liste: NonNullable<ReturnType<typeof useBackendCapabilities>["data"]>["capabilities"] }) {
  const parDomaine = new Map<string, typeof liste>();
  for (const c of liste) {
    const d = c.path.replace(/^\/api\/v1/, "").split("/")[1] || "racine";
    parDomaine.set(d, [...(parDomaine.get(d) ?? []), c]);
  }
  return (
    <div>
      {[...parDomaine.entries()].sort((a, b) => b[1].length - a[1].length).map(([domaine, routes]) => (
        <Repli key={domaine} titre={domaine} note={pluriel(routes.length, "route")}>
          <Grille nom={`Routes ${domaine}`} lignes={routes} cle={(c) => `${c.methods.join(",")}:${c.path}`} colonnes={[
            { titre: "Adresse", cellule: (c) => <code>{c.path}</code> }, { titre: "Méthode", cellule: (c) => c.methods.join(", ") },
            { titre: "Rôle", secondaire: true, cellule: (c) => c.summary || c.name || "non décrit" },
          ]} />
        </Repli>
      ))}
    </div>
  );
}
