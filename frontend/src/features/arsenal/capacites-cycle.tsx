"use client";

/** Le catalogue en ligne des compétences : on cherche, on ouvre, on choisit. L'installation se demande au-dessus, dans
 *  `capacites-hub.tsx`. */
import { useEffect, useState } from "react";
import { Bouton } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { useSkillsCatalogue, useSkillsRecherche } from "@/hooks/use-api";
import { pluriel } from "@/lib/noms";
import { DetailDuHub } from "./capacites-hub";
import { Volet } from "./capacites-pieces";

export function OngletCatalogue({ onChoisir }: { onChoisir?: (identifiant: string) => void }) {
  const [requete, setRequete] = useState("");
  const [saisie, setSaisie] = useState("");
  const [page, setPage] = useState(1);

  // La recherche part vers le catalogue DISTANT, et chaque appel fait réécrire à l'agent son index de 705 Ko. Câblée sur la
  // frappe, « obsidian » en déclenchait huit : on attend que la frappe s'arrête.
  useEffect(() => {
    const t = setTimeout(() => setRequete(saisie), 400);
    return () => clearTimeout(t);
  }, [saisie]);

  const hub = useSkillsCatalogue(page);
  const trouvees = useSkillsRecherche(requete);
  const enRecherche = requete.trim().length > 0;
  const liste = enRecherche ? trouvees : hub;
  const elements = liste.data?.elements ?? [];
  const pages = hub.data?.pages ?? 1;

  return (
    <section aria-label="Catalogue en ligne" className="space-y-3">
      <p className="max-w-prose text-corps text-hermes-muted">
        Consultation seule : l&apos;agent répond « installé » sans vérifier, même quand son contrôle de sécurité a refusé. Choisis une
        compétence ici, puis demande son installation : le résultat est alors relu sur le disque.
      </p>
      <label className="block max-w-md text-petit text-hermes-muted">Chercher dans le catalogue
        <input type="search" value={saisie} onChange={(e) => setSaisie(e.target.value)} placeholder="obsidian, tableur, vidéo…" className="b-champ mt-1 w-full !text-corps" />
      </label>
      <Volet requete={liste} vide={elements.length ? null : liste.data && !liste.data.disponible
        ? `L'agent n'a pas répondu : ${liste.data.erreur ?? "cause inconnue"}.` : "Rien ne correspond dans le catalogue."}>
        <p className="text-petit text-hermes-muted">
          {enRecherche ? `${pluriel(trouvees.data?.total ?? 0, "résultat")}${trouvees.data?.tronque ? ", les 20 premiers seulement" : ""}`
            : pluriel(hub.data?.total ?? 0, "compétence en ligne", "compétences en ligne")}
        </p>
        <div>
          {elements.map((e, i) => {
            const nom = e.name ?? e.identifier ?? "";
            return (
              <Repli key={`${nom}-${i}`} titre={<span title={e.identifier}>{nom}</span>} note={e.description}>
                <DetailDuHub nom={nom} />
                {e.identifier && onChoisir ? <Bouton className="mt-2" onClick={() => onChoisir(e.identifier as string)}>Choisir {nom}</Bouton> : null}
              </Repli>
            );
          })}
        </div>
        {!enRecherche && pages > 1 ? (
          <nav aria-label="Pages du catalogue" className="flex items-center gap-3 text-petit text-hermes-muted">
            <Bouton disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>Page précédente</Bouton>
            <span>page {page} sur {pages}</span>
            <Bouton disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Page suivante</Bouton>
          </nav>
        ) : null}
      </Volet>
    </section>
  );
}
